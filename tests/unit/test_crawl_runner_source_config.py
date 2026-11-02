"""
src/core/services/collection/crawl_runner.py의 SourceConfig 연동("운영자가 비활성화한 소스는 수집 큐에
들어가지 않는다") 최소 테스트. 실제 collector 네트워크 호출은 monkeypatch로 대체한다.
"""

import mongomock
import pytest

import src.core.services.collection.crawl_runner as crawl_runner
from src.collectors.outcome import CollectionOutcome
from src.infra.crawl_storage import MongoCrawlStorage
from src.infra.repositories.source_config_repository import SourceConfigRepository
from src.shared.errors.crawl import SourceDisabledError


class _FakeCollector:
    uses_collection_context = False
    outcome = None

    source = "youthcenter"

    def run(self, mode: str = "today") -> list[dict]:
        items = [{"source": "youthcenter", "policy_id": "1", "title": "t"}]
        self.outcome = CollectionOutcome(items=items, targets=len(items))
        return items


@pytest.fixture
def db():
    return mongomock.MongoClient()["test_crawl_runner_source_config"]


@pytest.fixture(autouse=True)
def fake_collectors(monkeypatch):
    monkeypatch.setattr(crawl_runner, "build_collectors", lambda: {"youthcenter": _FakeCollector()})


def test_run_source_proceeds_when_no_source_config_record_exists(db):
    """레코드가 아예 없으면(기존 운영 소스처럼) 기존 동작대로 실행돼야 한다 — SourceConfig
    도입이 기존 크롤링을 조용히 멈추면 안 됨."""
    result = crawl_runner.run_source(MongoCrawlStorage(db), "youthcenter")
    assert result["item_count"] == 1


def test_run_source_raises_when_explicitly_disabled(db):
    SourceConfigRepository(db).upsert(
        "youthcenter",
        {
            "name": "n",
            "collection_type": "API",
            "base_url": "https://x",
            "schedule": "s",
            "rate_limit": 1.0,
        },
    )
    # 기본값은 enabled=False이므로 upsert만으로 이미 비활성 상태

    with pytest.raises(SourceDisabledError):
        crawl_runner.run_source(MongoCrawlStorage(db), "youthcenter")


def test_run_source_proceeds_when_explicitly_enabled(db):
    repo = SourceConfigRepository(db)
    repo.upsert(
        "youthcenter",
        {
            "name": "n",
            "collection_type": "API",
            "base_url": "https://x",
            "schedule": "s",
            "rate_limit": 1.0,
        },
    )
    repo.set_enabled("youthcenter", True)

    result = crawl_runner.run_source(MongoCrawlStorage(db), "youthcenter")
    assert result["item_count"] == 1


def test_run_all_skips_disabled_sources_and_reports_them(db):
    SourceConfigRepository(db).upsert(
        "youthcenter",
        {
            "name": "n",
            "collection_type": "API",
            "base_url": "https://x",
            "schedule": "s",
            "rate_limit": 1.0,
        },
    )

    summary = crawl_runner.run_all(MongoCrawlStorage(db))

    assert summary["skipped"] == ["youthcenter"]
    assert summary["results"] == {}
    assert summary["failures"] == {}
