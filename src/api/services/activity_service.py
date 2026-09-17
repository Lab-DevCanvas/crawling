"""
ActivityService — 라우터와 리포지토리 사이의 비즈니스 로직 계층.

역할/범위: "무엇을, 왜" 하는지(예: 페이지네이션 상한 강제, 존재하지 않는 ID 처리)는 여기서 결정한다.
"어떻게 DB에서 가져오는지"는 모른다(ActivityRepository에 위임). 지금은 로직이 얇지만, 앞으로 여러
리포지토리를 조합하거나 캐싱/알림 등이 붙을 자리를 미리 분리해둔 것 — 라우터가 비대해지는 것을 막는다.
"""

from src.common.repositories.activity_repository import ActivityRepository

MAX_PAGE_SIZE = 100


class ActivityNotFoundError(Exception):
    def __init__(self, activity_id: str):
        self.activity_id = activity_id
        super().__init__(f"activity not found: {activity_id}")


class ActivityNotMergedError(Exception):
    """REQ-F-012 — 병합돼 있지 않은(또는 애초에 존재하지 않는) 문서를 원복하려 할 때."""

    def __init__(self, activity_id: str):
        self.activity_id = activity_id
        super().__init__(f"activity is not merged, nothing to unmerge: {activity_id}")


class ActivityService:
    def __init__(self, repository: ActivityRepository):
        self._repository = repository

    def list_activities(
        self,
        *,
        source: str | None,
        category: str | None,
        period_status: str | None,
        include_merged: bool = False,
        include_unpublished: bool = False,
        page: int,
        page_size: int,
    ) -> tuple[list[dict], int]:
        page_size = min(page_size, MAX_PAGE_SIZE)
        skip = max(page - 1, 0) * page_size
        return self._repository.find_many(
            source=source,
            category=category,
            period_status=period_status,
            include_merged=include_merged,
            include_unpublished=include_unpublished,
            skip=skip,
            limit=page_size,
        )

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
