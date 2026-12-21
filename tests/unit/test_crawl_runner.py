"""
src/core/services/collection/crawl_runner.py 최소 테스트 — 실제 collector 네트워크 호출 없이
`build_collectors()`를 가짜 collector 맵으로 monkeypatch해 run_source()/run_all()의
오케스트레이션(적재 + 실패 격리)을, 그리고 store_collector_result()의 저장 로직(raw 적재 + 정규화
+ common_activities 적재)을 mongomock으로 검증한다.

store_collector_result()가 지키는 불변조건: common_activities에 upsert된 문서는 반드시
first_collected_at/last_seen_at을 갖는다(ActivityRepository.upsert_one()이 채운다) — 이 두 필드가
비면 ActivityRead 스키마(필수 필드)와 어긋난다.
"""

import mongomock
import pytest

from src.collectors.outcome import CollectionOutcome
from src.core.services.collection import crawl_runner
from src.infra.crawl_storage import MongoCrawlStorage
from src.shared.errors.crawl import UnknownSourceError


class _FakeCollector:
    uses_collection_context = False
    outcome = None

    def __init__(
        self, source: str, items: list[dict] | None = None, error: Exception | None = None
    ):
        self.source = source
        self._items = items or []
        self._error = error

    def run(self, mode: str = "today") -> list[dict]:
        if self._error is not None:
            raise self._error
        self.outcome = CollectionOutcome(items=self._items, targets=len(self._items))
        return self._items


@pytest.fixture
def db():
    return mongomock.MongoClient()["test_crawl_runner"]


def _sample_item(native_id: str) -> dict:
    return {
        "source": "linkareer",
        "activity_id": native_id,
        "title": f"공모전 {native_id}",
        "organization": "테스트기관",
        "detail_url": f"https://example.com/{native_id}",
        "period_status": "ongoing",
        "period_start": None,
        "period_end": "2026-12-31",
        "raw_period_text": None,
    }


def test_run_source_stores_items_and_returns_summary(db, monkeypatch):
    fake = _FakeCollector("linkareer", items=[_sample_item("1")])
    monkeypatch.setattr(crawl_runner, "build_collectors", lambda: {"linkareer": fake})

    summary = crawl_runner.run_source(MongoCrawlStorage(db), "linkareer")

    assert summary["item_count"] == 1
    assert summary["raw_count"] == 1
    assert summary["common_count"] == 1
    assert summary["status"] == "SUCCESS"
    assert db["raw_linkareer"].count_documents({}) == 1
    assert db["common_activities"].count_documents({}) == 1


def test_run_source_unknown_source_raises(db, monkeypatch):
    monkeypatch.setattr(crawl_runner, "build_collectors", lambda: {})

    with pytest.raises(UnknownSourceError):
        crawl_runner.run_source(MongoCrawlStorage(db), "no-such-source")


def test_run_source_propagates_collector_failure(db, monkeypatch):
    fake = _FakeCollector("linkareer", error=RuntimeError("boom"))
    monkeypatch.setattr(crawl_runner, "build_collectors", lambda: {"linkareer": fake})

    with pytest.raises(RuntimeError, match="boom"):
        crawl_runner.run_source(MongoCrawlStorage(db), "linkareer")


def test_run_all_isolates_failures_per_source(db, monkeypatch):
    ok = _FakeCollector("linkareer", items=[_sample_item("1")])
    broken = _FakeCollector("allcon", error=RuntimeError("network down"))
    monkeypatch.setattr(
        crawl_runner, "build_collectors", lambda: {"linkareer": ok, "allcon": broken}
    )

    summary = crawl_runner.run_all(MongoCrawlStorage(db))

    assert summary["results"]["linkareer"]["raw_count"] == 1
    assert summary["failures"] == {"allcon": "network down"}


def test_store_collector_result_populates_raw_and_common_with_timestamps(db):
    items = [
        {
            "source": "linkareer",
            "activity_id": "1",
            "title": "테스트 공모전",
            "organization": "테스트기관",
            "detail_url": "https://example.com/1",
            "period_status": "ongoing",
            "period_start": None,
            "period_end": "2026-12-31",
            "raw_period_text": None,
        }
    ]

    stored = crawl_runner.store_collector_result(MongoCrawlStorage(db), "linkareer", items)

    assert stored.raw_count == 1
    assert stored.common_count == 1
    common_doc = db["common_activities"].find_one({"source": "linkareer", "source_native_id": "1"})
    assert common_doc is not None
    assert common_doc["first_collected_at"] is not None
    assert common_doc["last_seen_at"] is not None
    assert db["raw_linkareer"].find_one({"source_native_id": "1"}) is not None


def test_store_collector_result_skips_common_for_unregistered_source(db):
    items = [{"source": "data_go_kr", "title": "제목", "detail_url": "https://example.com/x"}]

    stored = crawl_runner.store_collector_result(
        MongoCrawlStorage(db), "unregistered_source", items
    )

    assert stored.raw_count == 1
    assert stored.common_count == 0
    assert db["common_activities"].count_documents({}) == 0


def _reposted(native_id: str) -> dict:
    return _sample_item(native_id) | {"title": "대학생 숏폼 영상 아이디어 공모전 참가자 모집"}


def test_a_repost_is_merged_in_the_round_that_collected_it(db, monkeypatch):
    storage = MongoCrawlStorage(db)
    for native_id in ("1", "2"):
        fake = _FakeCollector("linkareer", items=[_reposted(native_id)])
        monkeypatch.setattr(crawl_runner, "build_collectors", lambda fake=fake: {"linkareer": fake})
        summary = crawl_runner.run_source(storage, "linkareer")

    assert summary["merged_reposts"] == 1
    second = db["common_activities"].find_one({"source_native_id": "2"})
    assert second["merged_into"] == "linkareer:1"

    # 흡수된 공고를 사이트가 계속 보여 줘도 다시 갈라지지 않는다.
    again = crawl_runner.run_source(storage, "linkareer")
    assert again["merged_reposts"] == 0
    assert db["common_activities"].find_one({"source_native_id": "2"})["merged_into"]


def test_a_failed_merge_keeps_the_collection_and_is_reported(db, monkeypatch):
    fake = _FakeCollector("linkareer", items=[_sample_item("1")])
    monkeypatch.setattr(crawl_runner, "build_collectors", lambda: {"linkareer": fake})
    storage = MongoCrawlStorage(db)

    def broken(source):
        raise RuntimeError("조회 실패")

    monkeypatch.setattr(storage, "repost_subjects", broken)

    summary = crawl_runner.run_source(storage, "linkareer")

    assert summary["common_count"] == 1
    assert summary["merged_reposts"] == 0
    assert any("재게시" in one for one in summary["quality_issues"])
