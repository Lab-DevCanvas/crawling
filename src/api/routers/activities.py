"""
`/activities` 라우터 — 통합 common_activities 컬렉션에 대한 기초 CRUD API.

역할/범위: HTTP 계약(경로/쿼리파라미터/상태코드)만 정의한다. 비즈니스 로직은 ActivityService에,
DB 접근은 ActivityRepository에 위임한다(docs/layer-responsibilities.md). 이 파일은 데모/1차 구현
범위이며, 인증/권한(auth)은 아직 붙지 않았다 — 실제 운영 전환 시 별도 논의 필요(docs 마이그레이션 문서
"다음 단계" 참고).
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from src.api.deps import get_activity_service
from src.api.schemas.activity import ActivityCreate, ActivityListResponse, ActivityRead
from src.api.schemas.errors import ErrorDetail
from src.api.services.activity_service import ActivityNotFoundError, ActivityService

# 타입 애너테이션 명시 필수 — 없으면 mypy가 dict[int, dict[str, object]]로 추론해
# APIRouter.get/delete의 responses= 파라미터 타입(dict[int | str, dict[str, Any]])과 안 맞는다.
_NOT_FOUND_RESPONSE: dict[int | str, dict[str, Any]] = {
    status.HTTP_404_NOT_FOUND: {
        "model": ErrorDetail,
        "description": "activity_id에 해당하는 문서가 common_activities 컬렉션에 없음",
    }
}

router = APIRouter(prefix="/activities", tags=["activities"])


def _to_read_model(doc: dict) -> ActivityRead:
    """Mongo 문서 → ActivityRead. `opportunity_id`는 2026-09-04에 추가된 필드라, 그 이전에
    저장돼 다음 재수집(하루 2회)을 아직 안 거친 기존 문서에는 없을 수 있다 — 없으면
    `ActivityRepository.upsert_one()`과 동일한 규칙(f"{source}:{source_native_id}")으로
    여기서도 즉석 계산해 채운다. 재수집이 한 번 지나가면 DB에도 실제로 저장되어 이 폴백은
    더 이상 필요 없어진다(서브에이전트 리뷰에서 발견된 하위호환 문제 수정,
    logs/opportunity-collector.md 참고)."""
    fields = {k: v for k, v in doc.items() if k != "_id"}
    fields.setdefault("opportunity_id", f"{fields['source']}:{fields['source_native_id']}")
    return ActivityRead(id=str(doc["_id"]), **fields)


@router.get("", response_model=ActivityListResponse)
def list_activities(
    source: str | None = Query(default=None, description="예: 'linkareer', 'bokjiro'"),
    category: str | None = Query(default=None, description="예: 'contest', 'youth-policy'(REQ-F-010 8종 체계)"),
    period_status: str | None = Query(default=None, description="ongoing | upcoming | always_open | unknown"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    service: ActivityService = Depends(get_activity_service),
) -> ActivityListResponse:
    docs, total = service.list_activities(
        source=source, category=category, period_status=period_status, page=page, page_size=page_size
    )
    return ActivityListResponse(total=total, items=[_to_read_model(d) for d in docs])


@router.get("/{activity_id}", response_model=ActivityRead, responses=_NOT_FOUND_RESPONSE)
def get_activity(activity_id: str, service: ActivityService = Depends(get_activity_service)) -> ActivityRead:
    try:
        doc = service.get_activity(activity_id)
    except ActivityNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="activity not found")
    return _to_read_model(doc)


@router.put("", response_model=ActivityRead, status_code=status.HTTP_200_OK)
def upsert_activity(
    payload: ActivityCreate, service: ActivityService = Depends(get_activity_service)
) -> ActivityRead:
    """생성/수정을 겸하는 upsert. (source, source_native_id)가 같으면 기존 문서를 갱신한다."""
    doc = service.create_or_update_activity(payload.model_dump(mode="json"))
    return _to_read_model(doc)


@router.delete("/{activity_id}", status_code=status.HTTP_204_NO_CONTENT, responses=_NOT_FOUND_RESPONSE)
def delete_activity(activity_id: str, service: ActivityService = Depends(get_activity_service)) -> None:
    try:
        service.delete_activity(activity_id)
    except ActivityNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="activity not found")
