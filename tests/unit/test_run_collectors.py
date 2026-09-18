"""
scripts/run_collectors.py의 store_collector_result() 최소 테스트 — collector.run()의 실제 네트워크
호출 없이, "raw 적재 + 정규화 + common_activities 적재" 저장 로직만 mongomock으로 검증한다.

이 테스트가 지키려는 불변조건: common_activities에 upsert된 문서는 반드시 first_collected_at/
last_seen_at을 갖는다(ActivityRepository.upsert_one()이 채움) — 과거에 이 파일이 ActivityRepository
없이 직접 `$set`으로 upsert하던 시절에는 이 두 필드가 비어 ActivityRead 스키마(필수 필드)와
어긋나는 버그가 있었다.
"""

import importlib.util
import sys
from pathlib import Path

import mongomock

from src.infra.crawl_storage import MongoCrawlStorage

_MODULE_PATH = Path(__file__).resolve().parents[2] / "scripts" / "run_collectors.py"
_spec = importlib.util.spec_from_file_location("run_collectors", _MODULE_PATH)
run_collectors = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("run_collectors", run_collectors)
_spec.loader.exec_module(run_collectors)


def test_store_collector_result_populates_raw_and_common_with_timestamps():
    db = mongomock.MongoClient()["taco_infocroll_test"]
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

    raw_count, common_count = run_collectors.store_collector_result(
        MongoCrawlStorage(db), "linkareer", items
    )

    assert raw_count == 1
    assert common_count == 1
    common_doc = db["common_activities"].find_one({"source": "linkareer", "source_native_id": "1"})
    assert common_doc is not None
    assert common_doc["first_collected_at"] is not None
    assert common_doc["last_seen_at"] is not None
    assert db["raw_linkareer"].find_one({"source_native_id": "1"}) is not None


def test_store_collector_result_skips_common_for_unregistered_source():
    db = mongomock.MongoClient()["taco_infocroll_test"]
    items = [{"source": "data_go_kr", "title": "제목", "detail_url": "https://example.com/x"}]

    raw_count, common_count = run_collectors.store_collector_result(
        MongoCrawlStorage(db), "unregistered_source", items
    )

    assert raw_count == 1
    assert common_count == 0
    assert db["common_activities"].count_documents({}) == 0
