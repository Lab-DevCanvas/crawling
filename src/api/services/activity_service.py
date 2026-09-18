"""
ActivityService — 라우터와 리포지토리 사이의 비즈니스 로직 계층.

역할/범위: "무엇을, 왜" 하는지(예: 페이지네이션 상한 강제, 존재하지 않는 ID 처리)는 여기서 결정한다.
"어떻게 DB에서 가져오는지"는 모른다(ActivityRepository에 위임). 지금은 로직이 얇지만, 앞으로 여러
리포지토리를 조합하거나 캐싱/알림 등이 붙을 자리를 미리 분리해둔 것 — 라우터가 비대해지는 것을 막는다.
"""

from src.api.errors import ConflictError, NotFoundError, ValidationError
from src.common.refinement.quality_gate import HIDDEN, PUBLISHED, REVIEW_REQUIRED
from src.common.repositories.activity_repository import ActivityRepository

MAX_PAGE_SIZE = 100

# REQ-F-027 — 관리자가 publish_status에 수동으로 지정할 수 있는 값 전체(품질 게이트가 자동으로
# 매기는 PUBLISHED/REVIEW_REQUIRED뿐 아니라, 게이트가 절대 자동으로 매기지 않는 HIDDEN도 포함 —
# HIDDEN은 이 경로로만 지정 가능하다, src/common/refinement/quality_gate.py 모듈 docstring 참고).
ALLOWED_PUBLISH_STATUSES = {PUBLISHED, REVIEW_REQUIRED, HIDDEN}


class ActivityNotFoundError(NotFoundError):
    def __init__(self, activity_id: str):
        self.activity_id = activity_id
        super().__init__(f"activity not found: {activity_id}")


class ActivityNotMergedError(ConflictError):
    """REQ-F-012 — 병합돼 있지 않은(또는 애초에 존재하지 않는) 문서를 원복하려 할 때. 요청 자체는
    유효하지만 "원복할 대상이 없다"는 현재 상태와의 충돌이므로 404가 아니라 409(ConflictError)다."""

    def __init__(self, activity_id: str):
        self.activity_id = activity_id
        super().__init__(f"activity is not merged, nothing to unmerge: {activity_id}")


class InvalidPublishStatusError(ValidationError):
    """REQ-F-027 — 관리자가 PUBLISHED/REVIEW_REQUIRED/HIDDEN 중 하나가 아닌 값을 지정했을 때."""

    def __init__(self, publish_status: str):
        self.publish_status = publish_status
        super().__init__(f"invalid publish_status: {publish_status!r}")


class InvalidCursorError(ValidationError):
    """REQ-IF-001 — `GET /activities/search`의 `cursor` 파라미터가 유효한 Mongo ObjectId 문자열이
    아닐 때(예: 클라이언트가 손으로 조작한 값, 잘못 복사한 값). `ActivityRepository.find_many_cursor()`
    가 `ValueError`로 알리면 여기서 도메인 예외로 감싸 중앙 핸들러가 400으로 변환한다."""

    def __init__(self, cursor: str):
        self.cursor = cursor
        super().__init__(f"invalid cursor: {cursor!r}")


class ActivityService:
    def __init__(self, repository: ActivityRepository):
        self._repository = repository

    def list_activities(
        self,
        *,
        source: str | None,
        category: str | None,
        period_status: str | None,
        region: str | None = None,
        keyword: str | None = None,
        include_merged: bool = False,
        include_unpublished: bool = False,
        page: int,
        page_size: int,
    ) -> tuple[list[dict], int]:
        """`region`/`keyword`는 REQ-F-015가 `ActivityRepository`에 추가한 필터·검색 파라미터를
        그대로 전달한다 — 실제 이 파라미터를 받는 공개 검색 API(`GET /activities/search` 등)는
        REQ-IF-001(다음 요구사항)에서 라우터로 노출한다. 이번 라운드는 그 API가 호출할 서비스
        메서드까지만 준비해둔다."""
        page_size = min(page_size, MAX_PAGE_SIZE)
        skip = max(page - 1, 0) * page_size
        return self._repository.find_many(
            source=source,
            category=category,
            period_status=period_status,
            region=region,
            keyword=keyword,
            include_merged=include_merged,
            include_unpublished=include_unpublished,
            skip=skip,
            limit=page_size,
        )

    def search_activities(
        self,
        *,
        query: str | None = None,
        category: str | None = None,
        region: str | None = None,
        deadline_before: str | None = None,
        deadline_after: str | None = None,
        eligibility_field: str | None = None,
        include_unpublished: bool = False,
        cursor: str | None = None,
        limit: int = 20,
    ) -> tuple[list[dict], str | None]:
        """REQ-IF-001 — 웹 화면/AI Agent가 공유하는 공개 검색. `list_activities()`(오프셋)와
        달리 커서 기반이라 순회 도중 삽입/삭제가 있어도 중복·누락이 없다(설계 근거는
        `ActivityRepository.find_many_cursor()` docstring 참고). REVIEW_REQUIRED/HIDDEN/삭제된
        공고는 REQ-F-014의 기존 `include_unpublished` 패턴을 그대로 재사용해 기본적으로 제외한다
        (처리 규칙 3 "검토중·삭제·비공개 공고는 일반 응답에서 제외한다") — 새 플래그를 만들지 않는다."""
        limit = min(limit, MAX_PAGE_SIZE)
        try:
            return self._repository.find_many_cursor(
                category=category,
                region=region,
                keyword=query,
                eligibility_field=eligibility_field,
                deadline_before=deadline_before,
                deadline_after=deadline_after,
                include_unpublished=include_unpublished,
                cursor=cursor,
                limit=limit,
            )
        except ValueError as e:
            raise InvalidCursorError(cursor or "") from e

    def get_activity(self, activity_id: str) -> dict:
        doc = self._repository.find_by_id(activity_id)
        if doc is None:
            raise ActivityNotFoundError(activity_id)
        return doc

    def create_or_update_activity(self, activity: dict) -> dict:
        """단건 upsert 후 최신 문서를 반환한다(수동 등록/수정용 CRUD 엔드포인트에서 사용)."""
        activity_id = self._repository.upsert_one(activity)
        doc = self._repository.find_by_id(activity_id)
        assert doc is not None  # 방금 upsert한 문서라 반드시 존재함
        return doc

    def delete_activity(self, activity_id: str) -> None:
        deleted = self._repository.delete_by_id(activity_id)
        if not deleted:
            raise ActivityNotFoundError(activity_id)

    def unmerge_activity(self, activity_id: str) -> dict:
        """REQ-F-012 — `activity_id`(Mongo `_id`)로 지정한, 다른 문서에 흡수된 복제본을
        원복한다. 원복된 문서 자신을 반환한다(원복 후에는 `merged_into`가 `None`이라
        `GET /activities`에도 다시 나타난다)."""
        doc = self._repository.find_by_id(activity_id)
        if doc is None:
            raise ActivityNotFoundError(activity_id)
        unmerged = self._repository.unmerge_document(doc["opportunity_id"])
        if not unmerged:
            raise ActivityNotMergedError(activity_id)
        refreshed = self._repository.find_by_id(activity_id)
        assert refreshed is not None  # 방금 조회에 성공한 문서라 반드시 존재함
        return refreshed

    def list_review_queue(self, *, page: int, page_size: int) -> tuple[list[dict], int]:
        """REQ-F-027 — publish_status가 REVIEW_REQUIRED인 문서만 모아 관리자 품질 검토 화면에
        보여준다. `list_activities()`와 페이지네이션 규칙(MAX_PAGE_SIZE 상한)을 그대로 공유하되,
        `ActivityRepository.find_many()`의 `publish_status` 필터를 직접 지정해 REVIEW_REQUIRED
        하나만 정확히 조회한다(include_unpublished=True로 "PUBLISHED 이외 전부"를 받아온 뒤
        서비스 계층에서 다시 걸러내는 우회는 하지 않는다)."""
        page_size = min(page_size, MAX_PAGE_SIZE)
        skip = max(page - 1, 0) * page_size
        return self._repository.find_many(publish_status=REVIEW_REQUIRED, skip=skip, limit=page_size)

    def set_publish_status(self, activity_id: str, publish_status: str) -> dict:
        """REQ-F-027 — 관리자가 `activity_id`(Mongo `_id`) 문서의 publish_status를 수동으로
        지정한다. `publish_status`가 `ALLOWED_PUBLISH_STATUSES` 밖이면 대상 존재 여부를 확인하기
        전에 `InvalidPublishStatusError`를 던진다(입력 형식 자체가 잘못됐으므로 404보다 우선—
        라우터가 이를 400으로 변환한다)."""
        if publish_status not in ALLOWED_PUBLISH_STATUSES:
            raise InvalidPublishStatusError(publish_status)
        updated = self._repository.set_publish_status(activity_id, publish_status=publish_status)
        if not updated:
            raise ActivityNotFoundError(activity_id)
        doc = self._repository.find_by_id(activity_id)
        assert doc is not None  # 방금 갱신에 성공한 문서라 반드시 존재함
        return doc
