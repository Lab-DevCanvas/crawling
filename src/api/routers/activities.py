"""
`/activities` 라우터 — 통합 common_activities 컬렉션에 대한 기초 CRUD API + 공개 검색·상세 API.

역할/범위: HTTP 계약(경로/쿼리파라미터/상태코드)만 정의한다. 비즈니스 로직은 ActivityService에,
DB 접근은 ActivityRepository에 위임한다(docs/layer-responsibilities.md). 이 파일은 데모/1차 구현
범위이며, 인증/권한(auth)은 아직 붙지 않았다 — 실제 운영 전환 시 별도 논의 필요(docs 마이그레이션 문서
"다음 단계" 참고).

`GET /activities/search`(REQ-IF-001)는 웹 화면/AI Agent 공용 커서 페이지네이션 검색 API다 —
`GET /activities`(오프셋, 기존 FE SDK 계약)와 별개 경로로 뒀다(아래 함수 docstring과
docs/mongodb-schema.md REQ-IF-001 절 참고). `GET /activities/{activity_id}`(상세 조회)는 이미
정규화값+출처+갱신시각+근거(evidence)를 포함한 `ActivityRead`를 그대로 반환한다.
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from src.api.deps import get_activity_service
from src.api.schemas.activity import (
    ActivityCreate,
    ActivityListResponse,
    ActivityPublishStatusUpdate,
    ActivityRead,
    ActivitySearchResponse,
)
from src.api.schemas.errors import ErrorDetail
from src.api.services.activity_service import (
    ActivityNotFoundError,
    ActivityNotMergedError,
    ActivityService,
    InvalidCursorError,
    InvalidPublishStatusError,
)

_INVALID_CURSOR_RESPONSE: dict[int | str, dict[str, Any]] = {
    status.HTTP_400_BAD_REQUEST: {
        "model": ErrorDetail,
        "description": "cursor가 유효한 문서 식별자 형식이 아님",
    }
}

_NOT_MERGED_RESPONSE: dict[int | str, dict[str, Any]] = {
    status.HTTP_409_CONFLICT: {
        "model": ErrorDetail,
        "description": "activity_id 문서가 다른 문서에 흡수된 상태가 아님(원복할 대상이 없음)",
    }
}

_INVALID_PUBLISH_STATUS_RESPONSE: dict[int | str, dict[str, Any]] = {
    status.HTTP_400_BAD_REQUEST: {
        "model": ErrorDetail,
        "description": "publish_status가 PUBLISHED/REVIEW_REQUIRED/HIDDEN 중 하나가 아님",
    }
}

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
    include_merged: bool = Query(
        default=False,
        description=(
            "REQ-F-012 — 기본값 False는 다른 문서에 흡수된 복제본을 목록에서 숨긴다(병합의 목적). "
            "True로 주면 복제본까지 전부 보여준다(운영자가 병합 현황을 점검하거나 원복 대상을 "
            "찾을 때 사용 — 기존 API 소비자 입장에서는 동작 변화 없음, 기본값이 False라 명시적으로 "
            "켜야만 보임)."
        ),
    ),
    include_unpublished: bool = Query(
        default=False,
        description=(
            "REQ-F-014 — 기본값 False는 publish_status가 PUBLISHED인 문서만 보여준다(정제 신뢰도가 "
            "임계값 미만이거나 정제할 원문이 없어 REVIEW_REQUIRED로 표시된 문서, 관리자가 수동으로 "
            "HIDDEN 지정한 문서는 숨김). **동작 변경 주의**: 정제 배치가 실행된 이후에는 이 필터로 "
            "GET /activities의 노출 건수가 이전보다 줄어들 수 있다(REVIEW_REQUIRED 판정을 받은 "
            "문서만큼). True로 주면 관리자가 전체(REVIEW_REQUIRED/HIDDEN 포함)를 본다."
        ),
    ),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    service: ActivityService = Depends(get_activity_service),
) -> ActivityListResponse:
    docs, total = service.list_activities(
        source=source,
        category=category,
        period_status=period_status,
        include_merged=include_merged,
        include_unpublished=include_unpublished,
        page=page,
        page_size=page_size,
    )
    return ActivityListResponse(total=total, items=[_to_read_model(d) for d in docs])


@router.get("/review-queue", response_model=ActivityListResponse)
def list_review_queue(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    service: ActivityService = Depends(get_activity_service),
) -> ActivityListResponse:
    """REQ-F-027 — publish_status가 REVIEW_REQUIRED인 문서만 모은 관리자 품질 검토 큐. 이
    라우트는 `/{activity_id}`보다 먼저 등록해야 한다 — 안 그러면 FastAPI가 "review-queue"
    문자열을 `activity_id` 경로 파라미터로 매칭해버린다(경로 순서에 의존하는 부분이라 실수로
    옮기지 않도록 주의)."""
    docs, total = service.list_review_queue(page=page, page_size=page_size)
    return ActivityListResponse(total=total, items=[_to_read_model(d) for d in docs])


@router.get("/search", response_model=ActivitySearchResponse, responses=_INVALID_CURSOR_RESPONSE)
def search_activities(
    query: str | None = Query(default=None, description="검색어 — 제목/기관명/요약 대상(REQ-F-015 텍스트 색인 재사용)"),
    category: str | None = Query(default=None, description="예: 'contest', 'youth-policy'(REQ-F-010 8종 체계)"),
    region: str | None = Query(default=None, description="표준 지역 코드(REQ-F-009), 예: 'SEOUL'"),
    deadline_before: str | None = Query(
        default=None, description="ISO 날짜(YYYY-MM-DD) — 이 날짜 이전(포함)에 마감하는 공고만"
    ),
    deadline_after: str | None = Query(
        default=None, description="ISO 날짜(YYYY-MM-DD) — 이 날짜 이후(포함)에 마감하는 공고만"
    ),
    eligibility: str | None = Query(
        default=None,
        description=(
            "자격조건 필드 유형(age|region|education|employment|income|date, REQ-F-011) — 해당 "
            "유형의 구조화된 조건을 가진 공고만 걸러낸다. 실제 자격 충족 여부 판정(REQ-F-017~019)은 "
            "이 API의 범위가 아니다."
        ),
    ),
    include_unpublished: bool = Query(
        default=False,
        description="REQ-F-014 — 기본값 False는 PUBLISHED만 노출한다(관리자 전용, 처리 규칙 3).",
    ),
    cursor: str | None = Query(default=None, description="이전 응답의 next_cursor 값. 없으면 첫 페이지."),
    limit: int = Query(default=20, ge=1, le=100),
    service: ActivityService = Depends(get_activity_service),
) -> ActivitySearchResponse:
    """REQ-IF-001 — 웹 화면과 AI Agent가 함께 쓰는 공개 검색 API. `GET /activities`(오프셋
    페이지네이션, FE SDK가 이미 코드젠으로 소비 중)와 별개 엔드포인트다 — 커서 페이지네이션으로
    전환하면 기존 `page`/`page_size` 계약이 깨지므로, 새 검색 전용 경로로 추가했다
    (`docs/mongodb-schema.md`의 REQ-IF-001 절 "커서 vs 오프셋" 판단 근거 참고). `/{activity_id}`보다
    먼저 등록해야 한다 — 안 그러면 FastAPI가 "search" 문자열을 activity_id 경로 파라미터로
    매칭해버린다(`review-queue`와 동일한 이유)."""
    try:
        docs, next_cursor = service.search_activities(
            query=query,
            category=category,
            region=region,
            deadline_before=deadline_before,
            deadline_after=deadline_after,
            eligibility_field=eligibility,
            include_unpublished=include_unpublished,
            cursor=cursor,
            limit=limit,
        )
    except InvalidCursorError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid cursor")
    return ActivitySearchResponse(items=[_to_read_model(d) for d in docs], next_cursor=next_cursor)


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


@router.post(
    "/{activity_id}/unmerge",
    response_model=ActivityRead,
    responses={**_NOT_FOUND_RESPONSE, **_NOT_MERGED_RESPONSE},
)
def unmerge_activity(activity_id: str, service: ActivityService = Depends(get_activity_service)) -> ActivityRead:
    """REQ-F-012 — 자동 병합(다른 문서에 흡수됨)이 잘못됐을 때 운영자가 분리한다(원복). PM
    인터뷰 결정("관리자가 병합을 분리할 수 있는 구조")을 API로 노출한 것 — 원복 후 이 문서는
    `merged_into`가 사라져 일반 `GET /activities`(기본값)에도 다시 나타난다."""
    try:
        doc = service.unmerge_activity(activity_id)
    except ActivityNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="activity not found")
    except ActivityNotMergedError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="activity is not merged")
    return _to_read_model(doc)


@router.patch(
    "/{activity_id}/publish-status",
    response_model=ActivityRead,
    responses={**_NOT_FOUND_RESPONSE, **_INVALID_PUBLISH_STATUS_RESPONSE},
)
def update_publish_status(
    activity_id: str,
    payload: ActivityPublishStatusUpdate,
    service: ActivityService = Depends(get_activity_service),
) -> ActivityRead:
    """REQ-F-027 — 관리자가 품질 검토 화면에서 publish_status를 수동으로 지정한다. 품질 게이트
    (REQ-F-014)는 PUBLISHED/REVIEW_REQUIRED만 자동으로 매기므로, HIDDEN 지정과 REVIEW_REQUIRED ->
    PUBLISHED 승인은 이 경로로만 가능하다."""
    try:
        doc = service.set_publish_status(activity_id, payload.publish_status)
    except InvalidPublishStatusError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid publish_status")
    except ActivityNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="activity not found")
    return _to_read_model(doc)
