"""
MongoCrawlStorage — `CrawlStoragePort`(`src/core/ports/crawl_storage.py`)의 MongoDB 구현체.

역할/범위: MongoDB 핸들 하나를 들고 있다가 소스별 `RawRepository`와 공통 `ActivityRepository`/
`SourceConfigRepository`를 만들어 호출하는 얇은 어댑터다. 수집/적재 순서나 정규화 같은 판단은
전혀 갖지 않는다 — 그건 `src/core/services/collection/crawl_runner.py`가 소유한다.

이 어댑터가 `src/infra/`에 있는 이유: MongoDB 핸들(`pymongo`)과 구체 repository를 아는 코드는
전부 이 디렉토리에 둔다는 규칙(`docs/layer-responsibilities.md`)을 따른다.
"""

from pymongo.database import Database

from src.infra.repositories.activity_repository import ActivityRepository
from src.infra.repositories.raw_repository import RawRepository
from src.infra.repositories.source_config_repository import SourceConfigRepository


class MongoCrawlStorage:
    def __init__(self, db: Database):
        self._db = db

    def is_source_enabled(self, source: str) -> bool:
        return SourceConfigRepository(self._db).is_enabled(source)

    def store_raw_items(self, source: str, items: list[dict]) -> int:
        return RawRepository(self._db, source).upsert_many(items)

    def store_activities(self, activities: list[dict]) -> int:
        return ActivityRepository(self._db).upsert_many(activities)
