"""
`/raw/{source}` 라우터 — 소스별 raw 컬렉션(raw_<source>) 조회 + 수동 삭제 API.

역할/범위: HTTP 계약만 정의한다. source 값의 유효성은 `RawSource` Enum(SOURCE_REGISTRY에서 코드젠
생성됨, src/shared/generated/raw_source_enum.py)이 자동으로 걸러 잘못된 소스명이면 422로 응답한다 —
이 덕분에 오타 소스명으로 `raw_<오타>` 컬렉션이 실수로 생기는 일이 없다. 응답 필드 구성은 소스마다
다르다 — 그 소스별 필드를 타입으로 드러내는 응답 모델(`RawItemResponse`)은
`src/core/types/persistence/raw/<source>.py`의 dataclass에서
코드젠으로 생성한다(`scripts/gen_raw_item_schemas.py`). 응답 모델 조립은
`src/api/presenters/raw_presenter.py`, `responses=` 에러 응답 문서화 상수는
`src/api/responses/raw.py`에 있다(docs/layer-responsibilities.md).

생성/수정 API는 없다 — raw는 collector(`scripts/run_collectors.py`)만 채우는 원본 보존 컬렉션이다.
잘못 수집된 항목을 손으로 지울 수 있도록 삭제(DELETE)만 예외적으로 제공한다.

`RawItemNotFoundError`는 `AppError`(NotFoundError) 서브클래스라 여기서 `try/except`로 잡지 않는다 —
중앙 핸들러(src/api/errors/handlers.py)가 자동으로 404 Problem Details 응답으로 변환한다.
"""

from fastapi import APIRouter, Depends, Query, status

from src.api.auth.dependencies import require_operator
from src.api.deps import get_raw_service
from src.api.presenters.raw_presenter import (
    to_raw_item_response,
    to_raw_list_response,
    to_raw_version_list_response,
)
from src.api.responses.raw import NOT_FOUND_RESPONSE
from src.api.schemas.raw import RawItemResponse, RawListResponse, RawVersionListResponse
from src.api.services.raw_service import RawService
from src.shared.generated.raw_source_enum import RawSource

router = APIRouter(prefix="/raw", tags=["raw"])

# 운영자만 쓸 수 있어야 하는 경로에는 `OPERATOR_ONLY`를 붙인다. **기능 스위치가 꺼져 있으면
# 아무것도 확인하지 않고 통과시킨다**(지금의 의도된 상태 — docs/accounts-and-auth.md).
#
# 라우터 전체가 운영자용인 경우는 `src/api/main.py`가 한 자리에서 붙인다. 이 라우터는 조회가
# 공개이고 변경만 운영자용이라 **경로별로** 붙인다 — "이 메서드만"이라는 정보는 경로 옆에 있어야
# 읽힌다. 어느 경로가 어느 분류인지는 `tests/unit/test_operator_switch.py`가 전부 맞춰 본다.
OPERATOR_ONLY = [Depends(require_operator)]


@router.get("/{source}", response_model=RawListResponse)
def list_raw_items(
    source: RawSource,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    service: RawService = Depends(get_raw_service),
) -> RawListResponse:
    items, total = service.list_items(page=page, page_size=page_size)
    return to_raw_list_response(items, total)


@router.get("/{source}/{native_id}", response_model=RawItemResponse, responses=NOT_FOUND_RESPONSE)
def get_raw_item(
    source: RawSource, native_id: str, service: RawService = Depends(get_raw_service)
) -> RawItemResponse:
    """`native_id`의 현재(최신) 원본 문서를 그 소스의 응답 모델로 반환한다 — 응답 스키마는
    `source` 값으로 갈라지는 판별 유니온이라 소스별 필드가 openapi에 그대로 드러난다."""
    return to_raw_item_response(service.get_item(native_id))


@router.delete(
    "/{source}/{native_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=NOT_FOUND_RESPONSE,
    dependencies=OPERATOR_ONLY,
)
def delete_raw_item(
    source: RawSource, native_id: str, service: RawService = Depends(get_raw_service)
) -> None:
    """잘못 수집된 원본 항목 하나를 수동으로 삭제한다(생성/수정 API는 없음 — 위 모듈 docstring 참고)."""
    service.delete_item(native_id)


@router.get(
    "/{source}/{native_id}/versions",
    response_model=RawVersionListResponse,
    responses=NOT_FOUND_RESPONSE,
)
def list_raw_item_versions(
    source: RawSource, native_id: str, service: RawService = Depends(get_raw_service)
) -> RawVersionListResponse:
    """롤백 지원 API — `native_id`의 과거 버전 이력을 오래된 순으로 반환한다(현재 최신
    버전은 `GET /raw/{source}/{native_id}`로 따로 조회). 관리자가 여기서 되돌릴 `version` 번호를
    골라 아래 restore 엔드포인트를 호출한다."""
    versions = service.list_versions(native_id)
    return to_raw_version_list_response(native_id, versions)


@router.post(
    "/{source}/{native_id}/restore/{version}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=NOT_FOUND_RESPONSE,
    dependencies=OPERATOR_ONLY,
)
def restore_raw_item_version(
    source: RawSource, native_id: str, version: int, service: RawService = Depends(get_raw_service)
) -> None:
    """롤백 — `native_id`를 과거 `version`의 내용으로 되돌린다. 되돌리기 전 현재(최신)
    상태는 자동으로 버전 이력에 보관되므로 이 복원 자체도 되돌릴 수 있다(RawRepository.
    restore_version() 설계 참고). 존재하지 않는 native_id/version 조합이면 404.

    **주의**: raw를 되돌려도 `common_activities`의 정제 결과는 자동으로 재계산되지 않는다 —
    다음 정제 배치 실행 시 content_hash 변경이 감지되어 자동으로 재추출된다
    (docs/mongodb-schema.md 참고)."""
    service.restore_version(native_id, version)
