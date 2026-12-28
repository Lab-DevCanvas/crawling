"""
MongoCrawlStorage — `CrawlStoragePort`(`src/core/ports/crawl_storage.py`)의 MongoDB 구현체.

역할/범위: MongoDB 핸들 하나를 들고 있다가 소스별 `RawRepository`와 공통 `ActivityRepository`/
`SourceConfigRepository`를 만들어 호출하는 얇은 어댑터다. 수집/적재 순서나 정규화 같은 판단은
전혀 갖지 않는다 — 그건 `src/core/services/collection/crawl_runner.py`가 소유한다.

이 어댑터가 `src/infra/`에 있는 이유: MongoDB 핸들(`pymongo`)과 구체 repository를 아는 코드는
전부 이 디렉토리에 둔다는 규칙(`docs/layer-responsibilities.md`)을 따른다.
"""

from datetime import datetime

from pymongo.database import Database

from src.core.types.persistence.repost_subject import RepostSubject
from src.infra.repositories.activity_repository import ActivityRepository
from src.infra.repositories.collection_failure_repository import CollectionFailureRepository
from src.infra.repositories.raw_repository import RawRepository
from src.infra.repositories.source_config_repository import SourceConfigRepository
from src.infra.repositories.source_quota_repository import SourceQuotaRepository
from src.infra.retry import StorageRetry


class MongoCrawlStorage:
    def __init__(self, db: Database, retry: StorageRetry | None = None):
        self._db = db
        self._retry = retry if retry is not None else StorageRetry()

    def is_source_enabled(self, source: str) -> bool:
        return self._retry.call(lambda: SourceConfigRepository(self._db).is_enabled(source))

    def previous_items(self, source: str, ids: list[str]) -> dict[str, dict]:
        """같은 공고의 포스터 본문을 대조할 직전 원본을 일괄 조회한다."""
        return self._retry.call(
            lambda: RawRepository(self._db, source, ensure_indexes=False).find_by_native_ids(ids)
        )

    def store_raw_items(self, source: str, items: list[dict]) -> int:
        return self._retry.call(lambda: RawRepository(self._db, source).upsert_many(items))

    def store_activities(self, activities: list[dict]) -> int:
        return self._retry.call(lambda: ActivityRepository(self._db).upsert_many(activities))

    def repost_subjects(self, source: str) -> list[RepostSubject]:
        return self._retry.call(lambda: ActivityRepository(self._db).repost_subjects(source))

    def merge_repost(self, primary: str, duplicate: str, *, confidence: float) -> bool:
        return self._retry.call(
            lambda: ActivityRepository(self._db).merge_documents(
                primary, duplicate, confidence=confidence
            )
        )

    def store_failures(self, source: str, failures: list[dict]) -> int:
        return self._retry.call(
            lambda: CollectionFailureRepository(self._db).store(source, failures)
        )

    def last_collected_at(self, source: str) -> dict[str, datetime]:
        return self._retry.call(
            lambda: RawRepository(self._db, source, ensure_indexes=False).field_by_native_id(
                "last_seen_at"
            )
        )

    def is_quota_exhausted_today(self, source: str) -> bool:
        return self._retry.call(lambda: SourceQuotaRepository(self._db).is_exhausted_today(source))

    def mark_quota_exhausted(self, source: str) -> None:
        self._retry.call(lambda: SourceQuotaRepository(self._db).mark_exhausted(source))

    def storage_retries(self) -> int:
        return self._retry.retries
