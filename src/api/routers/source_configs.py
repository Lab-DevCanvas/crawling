"""
`/source-configs` 라우터 — 운영자용 소스 등록·수정·정책승인·활성화/비활성화 API.

역할/범위: HTTP 계약만 정의한다. Opportunity Collector 요구사항정의서 REQ-F-001(수집 소스
등록·설정)의 0단계 잔여 격차를 메운다 — 기존 `SOURCE_REGISTRY`(코드)와의 관계는
`src/common/dto/source_config.py` 상단 docstring 참고.

인증은 이번 라운드에도 붙이지 않는다(`/crawl-jobs`와 동일한 원칙 — 데모/내부용, 추후 별도 처리
예정). 삭제(DELETE) API는 없다 — 소스 활성화/비활성화 이력을 남기는 게 목적이라 "비활성화"로
충분하다(REQ-F-001 "소스 활성화·비활성화 이력" 요구사항).
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from src.api.deps import get_source_config_service
from src.api.schemas.errors import ErrorDetail
from src.api.schemas.source_config import (
    PolicyStatusUpdate,
    SourceConfigCreate,
    SourceConfigListResponse,
    SourceConfigRead,
)
from src.api.services.source_config_service import (
    InvalidCollectionTypeError,
    InvalidPolicyStatusError,
    PolicyNotApprovedError,
    SourceConfigNotFoundError,
    SourceConfigService,
)

router = APIRouter(prefix="/source-configs", tags=["source-configs"])

_NOT_FOUND_RESPONSE: dict[int | str, dict[str, Any]] = {
    status.HTTP_404_NOT_FOUND: {
        "model": ErrorDetail,
        "description": "source_id에 해당하는 문서가 source_configs 컬렉션에 없음",
    }
}


@router.get("", response_model=SourceConfigListResponse)
def list_source_configs(service: SourceConfigService = Depends(get_source_config_service)) -> SourceConfigListResponse:
    return SourceConfigListResponse(items=service.list_sources())  # type: ignore[arg-type]


@router.get("/{source_id}", response_model=SourceConfigRead, responses=_NOT_FOUND_RESPONSE)
def get_source_config(
    source_id: str, service: SourceConfigService = Depends(get_source_config_service)
) -> SourceConfigRead:
    try:
        return service.get_source(source_id)  # type: ignore[return-value]
    except SourceConfigNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="source config not found")


_UPSERT_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_422_UNPROCESSABLE_CONTENT: {
        "model": ErrorDetail,
        "description": "collection_type이 API/STATIC_WEB/DYNAMIC_WEB/FILE 중 하나가 아님",
    }
}


@router.put("/{source_id}", response_model=SourceConfigRead, responses=_UPSERT_RESPONSES)
def upsert_source_config(
    source_id: str,
    payload: SourceConfigCreate,
    service: SourceConfigService = Depends(get_source_config_service),
) -> SourceConfigRead:
    """등록·수정 공통(REQ-F-001). 신규 소스면 `policy_status=PENDING`/`enabled=false`로 생성된다 —
    승인·활성화는 별도 엔드포인트(POST .../activate)로만 가능하다."""
    try:
        return service.upsert_source(source_id, payload.model_dump())  # type: ignore[return-value]
    except InvalidCollectionTypeError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(e))


@router.put("/{source_id}/policy-status", response_model=SourceConfigRead, responses=_NOT_FOUND_RESPONSE)
def update_policy_status(
    source_id: str,
    payload: PolicyStatusUpdate,
    service: SourceConfigService = Depends(get_source_config_service),
) -> SourceConfigRead:
    try:
        return service.update_policy_status(source_id, payload.policy_status)  # type: ignore[return-value]
    except SourceConfigNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="source config not found")
    except InvalidPolicyStatusError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(e))


_ACTIVATE_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_404_NOT_FOUND: {
        "model": ErrorDetail,
        "description": "source_id에 해당하는 문서가 source_configs 컬렉션에 없음",
    },
    status.HTTP_409_CONFLICT: {
        "model": ErrorDetail,
        "description": "policy_status가 APPROVED가 아니어서 활성화할 수 없음(REQ-F-001 처리 규칙 3)",
    },
}


@router.post("/{source_id}/activate", response_model=SourceConfigRead, responses=_ACTIVATE_RESPONSES)
def activate_source(
    source_id: str, service: SourceConfigService = Depends(get_source_config_service)
) -> SourceConfigRead:
    """`enabled=true`로 전환한다 — `policy_status`가 `APPROVED`일 때만 허용된다(그 외는 409)."""
    try:
        return service.activate(source_id)  # type: ignore[return-value]
    except SourceConfigNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="source config not found")
    except PolicyNotApprovedError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))


@router.post("/{source_id}/deactivate", response_model=SourceConfigRead, responses=_NOT_FOUND_RESPONSE)
def deactivate_source(
    source_id: str, service: SourceConfigService = Depends(get_source_config_service)
) -> SourceConfigRead:
    """`enabled=false`로 전환한다 — 정책 상태와 무관하게 언제든 가능하다."""
    try:
        return service.deactivate(source_id)  # type: ignore[return-value]
    except SourceConfigNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="source config not found")
