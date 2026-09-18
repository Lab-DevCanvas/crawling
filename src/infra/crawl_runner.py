"""
MongoCrawlRunner — `CrawlRunnerPort`(`src/core/ports/crawl_runner.py`)의 MongoDB 구현체.

역할/범위: MongoDB 핸들로 저장 어댑터(`MongoCrawlStorage`)를 만들어
`src/core/services/collection/crawl_runner.py`의 실행 함수에 넘기는 얇은 어댑터다. 수집/적재 로직 자체는
전혀 갖지 않는다 — 그 로직은 `scripts/run_collectors.py`(API 서버 없이 단독 실행)와 공유해야
하므로 `src/core/services/collection/crawl_runner.py`가 계속 소유한다.

이 어댑터가 `src/infra/`에 있는 이유: MongoDB 핸들(`pymongo`)을 아는 코드는 전부 이 디렉토리에
둔다는 규칙(`docs/layer-responsibilities.md`)을 따른다.
"""

from pymongo.database import Database

from src.core.services.collection.crawl_runner import build_collectors, run_all, run_source
from src.infra.crawl_storage import MongoCrawlStorage


class MongoCrawlRunner:
    def __init__(self, db: Database):
        self._storage = MongoCrawlStorage(db)

    def known_sources(self) -> set[str]:
        return set(build_collectors())

    def run_source(self, source: str) -> dict:
        return run_source(self._storage, source)

    def run_all(self) -> dict:
        return run_all(self._storage)
