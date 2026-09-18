"""
`/source-configs` 라우터 — 운영자용 소스 등록·수정·정책승인·활성화/비활성화 API.

역할/범위: HTTP 계약만 정의한다. 코드에 하드코딩된 수집기 목록(`src/collectors/registry.py`의
`SOURCE_REGISTRY`)과 이 컬렉션의 관계는 `src/core/types/persistence/source_config.py` 상단
docstring 참고. 응답 모델 조립은 `src/api/presenters/source_config_presenter.py`, `responses=`
에러 응답 문서화 상수는 `src/api/responses/source_configs.py`에 있다
(docs/layer-responsibilities.md).

인증은 아직 붙지 않았다(`/crawl-jobs`와 동일한 원칙 — 데모/내부용). 삭제(DELETE) API는 없다 —
소스 활성화/비활성화 이력을 남기는 게 목적이라 "비활성화"로 충분하다.

이 파일의 서비스 계층이 던지는 `SourceConfigNotFoundError`(404)/`InvalidCollectionTypeError`(422)/
`InvalidPolicyStatusError`(422)/`PolicyNotApprovedError`(409)는 모두 `AppError` 서브클래스라 여기서
`try/except`로 잡지 않는다 — 중앙 핸들러(src/api/errors/handlers.py)가 자동으로 Problem Details 응답으로
변환한다.
"""

from fastapi import APIRouter, Depends

from src.api.deps import get_source_config_service
from src.api.presenters.source_config_presenter import (
    to_source_config_list_response,
    to_source_config_read,
)
from src.api.responses.source_configs import (
    INVALID_COLLECTION_TYPE_RESPONSE,
    NOT_FOUND_RESPONSE,
    POLICY_NOT_APPROVED_RESPONSE,
)
from src.api.schemas.source_config import (
    PolicyStatusUpdate,
    SourceConfigCreate,
    SourceConfigListResponse,
    SourceConfigRead,
)
from src.api.services.source_config_service import SourceConfigService

router = APIRouter(prefix="/source-configs", tags=["source-configs"])


@router.get("", response_model=SourceConfigListResponse)
def list_source_configs(
    service: SourceConfigService = Depends(get_source_config_service),
) -> SourceConfigListResponse:
    return to_source_config_list_response(service.list_sources())


@router.get("/{source_id}", response_model=SourceConfigRead, responses=NOT_FOUND_RESPONSE)
def get_source_config(
    source_id: str, service: SourceConfigService = Depends(get_source_config_service)
) -> SourceConfigRead:
    return to_source_config_read(service.get_source(source_id))


@router.put(
    "/{source_id}", response_model=SourceConfigRead, responses=INVALID_COLLECTION_TYPE_RESPONSE
)
def upsert_source_config(
    source_id: str,
    payload: SourceConfigCreate,
    service: SourceConfigService = Depends(get_source_config_service),
) -> SourceConfigRead:
    """등록·수정 공통. 신규 소스면 `policy_status=PENDING`/`enabled=false`로 생성된다 —
    승인·활성화는 별도 엔드포인트(POST .../activate)로만 가능하다."""
    return to_source_config_read(service.upsert_source(source_id, payload.model_dump()))


@router.put(
    "/{source_id}/policy-status", response_model=SourceConfigRead, responses=NOT_FOUND_RESPONSE
)
def update_policy_status(
    source_id: str,
    payload: PolicyStatusUpdate,
    service: SourceConfigService = Depends(get_source_config_service),
) -> SourceConfigRead:
    return to_source_config_read(service.update_policy_status(source_id, payload.policy_status))


@router.post(
    "/{source_id}/activate",
    response_model=SourceConfigRead,
    responses={**NOT_FOUND_RESPONSE, **POLICY_NOT_APPROVED_RESPONSE},
)
def activate_source(
    source_id: str, service: SourceConfigService = Depends(get_source_config_service)
) -> SourceConfigRead:
    """`enabled=true`로 전환한다 — `policy_status`가 `APPROVED`일 때만 허용된다(그 외는 409)."""
    return to_source_config_read(service.activate(source_id))


@router.post(
    "/{source_id}/deactivate", response_model=SourceConfigRead, responses=NOT_FOUND_RESPONSE
)
def deactivate_source(
    source_id: str, service: SourceConfigService = Depends(get_source_config_service)
) -> SourceConfigRead:
    """`enabled=false`로 전환한다 — 정책 상태와 무관하게 언제든 가능하다."""
    return to_source_config_read(service.deactivate(source_id))
