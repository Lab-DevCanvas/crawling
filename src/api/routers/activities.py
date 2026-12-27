"""
`/activities` 라우터 — 통합 common_activities 컬렉션에 대한 기초 CRUD API + 공개 검색·상세 API.

역할/범위: 경로·HTTP 메서드·상태코드와 얇은 핸들러(파라미터 파싱 → 서비스 호출 → presenter로 응답
변환)만 둔다. 비즈니스 로직은 ActivityService에, DB 접근은 ActivityRepository에 위임한다. 응답 모델
조립은 `src/api/presenters/activity_presenter.py`, `responses=` 에러 응답 문서화 상수는
`src/api/responses/activities.py`, 쿼리 파라미터 설명·제약은 `src/api/params/activities.py`에 있다
(docs/layer-responsibilities.md). 인증/권한(auth)은 아직 붙지 않았다.

`GET /activities/search`는 웹 화면/AI Agent 공용 커서 페이지네이션 검색 API로, `GET /activities`
(오프셋 페이지네이션)와 별개 경로다. `GET /activities/{activity_id}`(상세 조회)는 정규화값+출처+
갱신시각+근거(evidence)를 포함한 `ActivityRead`를 그대로 반환한다.

라우트 등록 순서 주의: FastAPI는 등록 순서대로 경로를 매칭하므로 `/home`, `/browse`, `/review-queue`와 `/search`는
반드시 `/{activity_id}`보다 먼저 등록한다.
"""

from fastapi import APIRouter, Depends, status

from src.api.auth.dependencies import require_operator
from src.api.deps import get_activity_service
from src.api.params.activities import (
    BrowseKeywordQuery,
    CategoryQuery,
    CursorQuery,
    DeadlineAfterQuery,
    DeadlineBeforeQuery,
    EligibilityQuery,
    IncludeMergedQuery,
    LimitQuery,
    ListIncludeUnpublishedQuery,
    MainCategoryQuery,
    PageQuery,
    PageSizeQuery,
    PeriodStatusQuery,
    RegionQuery,
    SearchIncludeUnpublishedQuery,
    SearchTextQuery,
    SourceQuery,
    SubCategoriesQuery,
)
from src.api.presenters.activity_presenter import (
    to_activity_list_response,
    to_activity_read,
    to_activity_search_response,
    to_browse_response,
    to_home_response,
)
from src.api.responses.activities import (
    INVALID_CURSOR_RESPONSE,
    INVALID_PUBLISH_STATUS_RESPONSE,
    NOT_FOUND_RESPONSE,
    NOT_MERGED_RESPONSE,
)
from src.api.schemas.activity import (
    ActivityCreate,
    ActivityListResponse,
    ActivityPublishStatusUpdate,
    ActivityRead,
    ActivitySearchResponse,
    BrowseResponse,
    HomeResponse,
)
from src.api.services.activity_service import ActivityService

router = APIRouter(prefix="/activities", tags=["activities"])

# 운영자만 쓸 수 있어야 하는 경로에는 `OPERATOR_ONLY`를 붙인다. **기능 스위치가 꺼져 있으면
# 아무것도 확인하지 않고 통과시킨다**(지금의 의도된 상태 — docs/accounts-and-auth.md).
#
# 라우터 전체가 운영자용인 경우는 `src/api/main.py`가 한 자리에서 붙인다. 이 라우터는 조회가
# 공개이고 변경만 운영자용이라 **경로별로** 붙인다 — "이 메서드만"이라는 정보는 경로 옆에 있어야
# 읽힌다. 어느 경로가 어느 분류인지는 `tests/unit/test_operator_switch.py`가 전부 맞춰 본다.
OPERATOR_ONLY = [Depends(require_operator)]


@router.get("", response_model=ActivityListResponse)
def list_activities(
    source: SourceQuery = None,
    category: CategoryQuery = None,
    main_category: MainCategoryQuery = None,
    sub_categories: SubCategoriesQuery = None,
    period_status: PeriodStatusQuery = None,
    include_merged: IncludeMergedQuery = False,
    include_unpublished: ListIncludeUnpublishedQuery = False,
    page: PageQuery = 1,
    page_size: PageSizeQuery = 20,
    service: ActivityService = Depends(get_activity_service),
) -> ActivityListResponse:
    docs, total = service.list_activities(
        source=source,
        category=category,
        main_category=main_category,
        sub_categories=sub_categories,
        period_status=period_status,
        include_merged=include_merged,
        include_unpublished=include_unpublished,
        page=page,
        page_size=page_size,
    )
    return to_activity_list_response(docs, total)


@router.get("/calendar", response_model=ActivityListResponse)
def activity_calendar(
    service: ActivityService = Depends(get_activity_service),
) -> ActivityListResponse:
    """달력용 공개 공고를 공모전·정책·대외활동·채용별 최대 25건씩 제공한다."""
    items = service.calendar()
    return to_activity_list_response(items, len(items))


@router.get("/home", response_model=HomeResponse)
def activity_home(service: ActivityService = Depends(get_activity_service)) -> HomeResponse:
    """최근 공고 100건과 오늘 신규 공고 첫 20건 및 각 전체 건수."""
    return to_home_response(service.home())


@router.get("/browse", response_model=BrowseResponse)
def browse_activities(
    main_category: MainCategoryQuery = None,
    sub_categories: SubCategoriesQuery = None,
    page: PageQuery = 1,
    page_size: PageSizeQuery = 20,
    include_expired: bool = False,
    today_only: bool = False,
    keyword: BrowseKeywordQuery = None,
    service: ActivityService = Depends(get_activity_service),
) -> BrowseResponse:
    """공개 공고 카드와 분류명. 제목·기관·요약에서 검색어를 찾는다. 기본은 마감 제외, 오늘 신규는 최초 수집일 기준."""
    data = service.browse(
        main=main_category,
        subs=sub_categories,
        page=page,
        page_size=page_size,
        include_expired=include_expired,
        today_only=today_only,
        keyword=keyword,
    )
    return to_browse_response(data, page, page_size)


@router.get("/review-queue", response_model=ActivityListResponse, dependencies=OPERATOR_ONLY)
def list_review_queue(
    page: PageQuery = 1,
    page_size: PageSizeQuery = 20,
    service: ActivityService = Depends(get_activity_service),
) -> ActivityListResponse:
    """publish_status가 REVIEW_REQUIRED인 문서만 모은 관리자 품질 검토 큐. 이
    라우트는 `/{activity_id}`보다 먼저 등록해야 한다 — 안 그러면 FastAPI가 "review-queue"
    문자열을 `activity_id` 경로 파라미터로 매칭해버린다(경로 순서에 의존하는 부분이라 실수로
    옮기지 않도록 주의)."""
    docs, total = service.list_review_queue(page=page, page_size=page_size)
    return to_activity_list_response(docs, total)


@router.get("/search", response_model=ActivitySearchResponse, responses=INVALID_CURSOR_RESPONSE)
def search_activities(
    query: SearchTextQuery = None,
    category: CategoryQuery = None,
    main_category: MainCategoryQuery = None,
    sub_categories: SubCategoriesQuery = None,
    region: RegionQuery = None,
    deadline_before: DeadlineBeforeQuery = None,
    deadline_after: DeadlineAfterQuery = None,
    eligibility: EligibilityQuery = None,
    include_unpublished: SearchIncludeUnpublishedQuery = False,
    cursor: CursorQuery = None,
    limit: LimitQuery = 20,
    service: ActivityService = Depends(get_activity_service),
) -> ActivitySearchResponse:
    """웹 화면과 AI Agent가 함께 쓰는 공개 검색 API. `GET /activities`(오프셋
    페이지네이션, FE SDK가 이미 코드젠으로 소비 중)와 별개 엔드포인트다 — 커서 페이지네이션으로
    전환하면 기존 `page`/`page_size` 계약이 깨지므로 검색 전용 경로를 따로 둔다
    (`docs/mongodb-schema.md`의 "`GET /activities/search` — `GET /activities`와 별개의
    엔드포인트" 절 참고). `/{activity_id}`보다
    먼저 등록해야 한다 — 안 그러면 FastAPI가 "search" 문자열을 activity_id 경로 파라미터로
    매칭해버린다(`review-queue`와 동일한 이유). `InvalidCursorError`(400)는 여기서 잡지 않는다 —
    `AppError` 서브클래스라 중앙 핸들러(src/api/errors/handlers.py)가 자동으로 변환한다."""
    docs, next_cursor = service.search_activities(
        query=query,
        category=category,
        main_category=main_category,
        sub_categories=sub_categories,
        region=region,
        deadline_before=deadline_before,
        deadline_after=deadline_after,
        eligibility_field=eligibility,
        include_unpublished=include_unpublished,
        cursor=cursor,
        limit=limit,
    )
    return to_activity_search_response(docs, next_cursor)


@router.get("/{activity_id}", response_model=ActivityRead, responses=NOT_FOUND_RESPONSE)
def get_activity(
    activity_id: str, service: ActivityService = Depends(get_activity_service)
) -> ActivityRead:
    doc = service.get_activity(activity_id)
    return to_activity_read(doc)


@router.put(
    "",
    response_model=ActivityRead,
    status_code=status.HTTP_200_OK,
    dependencies=OPERATOR_ONLY,
)
def upsert_activity(
    payload: ActivityCreate, service: ActivityService = Depends(get_activity_service)
) -> ActivityRead:
    """생성/수정을 겸하는 upsert. (source, source_native_id)가 같으면 기존 문서를 갱신한다."""
    doc = service.create_or_update_activity(payload.model_dump(mode="json"))
    return to_activity_read(doc)


@router.delete(
    "/{activity_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=NOT_FOUND_RESPONSE,
    dependencies=OPERATOR_ONLY,
)
def delete_activity(
    activity_id: str, service: ActivityService = Depends(get_activity_service)
) -> None:
    service.delete_activity(activity_id)


@router.post(
    "/{activity_id}/unmerge",
    response_model=ActivityRead,
    responses={**NOT_FOUND_RESPONSE, **NOT_MERGED_RESPONSE},
    dependencies=OPERATOR_ONLY,
)
def unmerge_activity(
    activity_id: str, service: ActivityService = Depends(get_activity_service)
) -> ActivityRead:
    """자동 병합(다른 문서에 흡수됨)이 잘못됐을 때 운영자가 분리한다(원복). 원복 후 이 문서는
    `merged_into`가 사라져 일반 `GET /activities`(기본값)에도 다시 나타난다."""
    doc = service.unmerge_activity(activity_id)
    return to_activity_read(doc)


@router.patch(
    "/{activity_id}/publish-status",
    response_model=ActivityRead,
    responses={**NOT_FOUND_RESPONSE, **INVALID_PUBLISH_STATUS_RESPONSE},
    dependencies=OPERATOR_ONLY,
)
def update_publish_status(
    activity_id: str,
    payload: ActivityPublishStatusUpdate,
    service: ActivityService = Depends(get_activity_service),
) -> ActivityRead:
    """관리자가 품질 검토 화면에서 publish_status를 수동으로 지정한다. 품질 게이트
    (정제 배치)는 PUBLISHED/REVIEW_REQUIRED만 자동으로 매기므로, HIDDEN 지정과 REVIEW_REQUIRED ->
    PUBLISHED 승인은 이 경로로만 가능하다."""
    doc = service.set_publish_status(activity_id, payload.publish_status)
    return to_activity_read(doc)
