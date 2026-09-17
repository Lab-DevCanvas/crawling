"""
`/raw/{source}` 라우터 — 소스별 raw 컬렉션(raw_<source>) 조회 + 수동 삭제 API.

역할/범위: HTTP 계약만 정의한다. source 값의 유효성은 `RawSource` Enum(SOURCE_REGISTRY에서 코드젠
생성됨, src/common/generated/raw_source_enum.py)이 자동으로 걸러 잘못된 소스명이면 422로 응답한다 — 이 덕분에 오타 소스명으로
`raw_<오타>` 컬렉션이 실수로 생기는 일이 없다. 응답 필드 구성은 소스마다 다르며 정확한 필드는
`src/common/dto/raw/<source>.py`를 본다.

생성/수정 API는 없다 — raw는 collector(`scripts/run_collectors.py`)만 채우는 원본 보존 컬렉션이다.
잘못 수집된 항목을 손으로 지울 수 있도록 삭제(DELETE)만 예외적으로 제공한다.
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from src.api.deps import get_raw_service
from src.api.schemas.errors import ErrorDetail
from src.api.schemas.raw import RawListResponse, RawVersionListResponse
from src.api.services.raw_service import RawItemNotFoundError, RawService
from src.common.generated.raw_source_enum import RawSource

router = APIRouter(prefix="/raw", tags=["raw"])

# 타입 애너테이션 명시 필수 — src/api/routers/activities.py의 _NOT_FOUND_RESPONSE와 동일한 이유.
_NOT_FOUND_RESPONSE: dict[int | str, dict[str, Any]] = {
    status.HTTP_404_NOT_FOUND: {
        "model": ErrorDetail,
        "description": "native_id에 해당하는 원본 항목이 raw_<source> 컬렉션에 없음",
    }
}


@router.get("/{source}", response_model=RawListResponse)
def list_raw_items(
    source: RawSource,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    service: RawService = Depends(get_raw_service),
) -> RawListResponse:
    items, total = service.list_items(page=page, page_size=page_size)
    return RawListResponse(total=total, items=items)


@router.get("/{source}/{native_id}", responses=_NOT_FOUND_RESPONSE)
def get_raw_item(
    source: RawSource, native_id: str, service: RawService = Depends(get_raw_service)
) -> dict:
    try:
        return service.get_item(native_id)
    except RawItemNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="raw item not found")


@router.delete("/{source}/{native_id}", status_code=status.HTTP_204_NO_CONTENT, responses=_NOT_FOUND_RESPONSE)
def delete_raw_item(
    source: RawSource, native_id: str, service: RawService = Depends(get_raw_service)
) -> None:
    """잘못 수집된 원본 항목 하나를 수동으로 삭제한다(생성/수정 API는 없음 — 위 모듈 docstring 참고)."""
    try:
        service.delete_item(native_id)
    except RawItemNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="raw item not found")


@router.get(
    "/{source}/{native_id}/versions", response_model=RawVersionListResponse, responses=_NOT_FOUND_RESPONSE
)
def list_raw_item_versions(
    source: RawSource, native_id: str, service: RawService = Depends(get_raw_service)
) -> RawVersionListResponse:
    """REQ-F-028(롤백) 지원 API — `native_id`의 과거 버전 이력을 오래된 순으로 반환한다(현재 최신
    버전은 `GET /raw/{source}/{native_id}`로 따로 조회). 관리자가 여기서 되돌릴 `version` 번호를
    골라 아래 restore 엔드포인트를 호출한다."""
    try:
        versions = service.list_versions(native_id)
    except RawItemNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="raw item not found")
    return RawVersionListResponse(native_id=native_id, versions=versions)


@router.post(
    "/{source}/{native_id}/restore/{version}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_NOT_FOUND_RESPONSE,
)
def restore_raw_item_version(
    source: RawSource, native_id: str, version: int, service: RawService = Depends(get_raw_service)
) -> None:
    """REQ-F-028(롤백) — `native_id`를 과거 `version`의 내용으로 되돌린다. 되돌리기 전 현재(최신)
    상태는 자동으로 버전 이력에 보관되므로 이 복원 자체도 되돌릴 수 있다(RawRepository.
    restore_version() 설계 참고). 존재하지 않는 native_id/version 조합이면 404.

    **주의**: raw를 되돌려도 `common_activities`의 정제 결과는 자동으로 재계산되지 않는다 —
    다음 정제 배치 실행 시 content_hash 변경이 감지되어 자동으로 재추출된다
    (docs/mongodb-schema.md 참고)."""
    try:
        service.restore_version(native_id, version)
    except RawItemNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="raw item or version not found")
