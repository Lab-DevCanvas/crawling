"""`scripts/gather_evaluation_evidence.py`의 계약 테스트.

역할/범위: 증거 수집이 만드는 JSON이 `scripts/evaluate_pipelines.py`의 읽기 함수에 그대로
들어가는지(모양 불일치가 이 작업이 막으려는 실패다), 그리고 0건·실패 회차가 증거에서 사라지지
않는지를 고정한다. 저장소는 mongomock만 쓴다.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import mongomock
import pytest

from src.collectors.registry import SOURCE_REGISTRY
from src.shared.config.required_fields import SourceFields, load_required_fields

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 11, 8, 3, 0, tzinfo=UTC)


def _load(name: str):
    path = CRAWLING_ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"{name}_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def gather(monkeypatch):
    module = _load("gather_evaluation_evidence")
    monkeypatch.setattr(module, "load_env_file", lambda: None)
    return module


@pytest.fixture
def db():
    return mongomock.MongoClient()["gather_test"]


def _round(db, source, status, result, *, minutes=0):
    db["crawl_jobs"].insert_one(
        {
            "source": source,
            "status": status,
            "result": result,
            "created_at": NOW - timedelta(minutes=minutes),
        }
    )


def _entry(document, source):
    return next(e for e in document["sources"] if e["source"] == source)


def test_zero_stored_completed_round_is_still_emitted(gather, db):
    _round(db, "bokjiro", "completed", {"raw_count": 0, "targets": 0, "failed": 0})
    document = gather.gather_collection(db, load_required_fields(), now=NOW, window_hours=30)
    entry = _entry(document, "bokjiro")
    assert (entry["listed"], entry["stored"]) == (0, 0)
    assert len(document["sources"]) == len(SOURCE_REGISTRY)


def test_failed_round_produces_entry_with_listed_targets(gather, db):
    _round(db, "saramin", "failed", {"raw_count": 0, "targets": 5, "failed": 5})
    entry = _entry(
        gather.gather_collection(db, load_required_fields(), now=NOW, window_hours=30),
        "saramin",
    )
    assert (entry["listed"], entry["stored"]) == (5, 0)


def test_orchestrator_row_vocabulary_maps_to_same_fields(gather):
    assert gather.listed_and_stored({"collected": 7, "failed_items": 3}) == (10, 7)
    assert gather.listed_and_stored({"raw_count": 4, "targets": 0}) == (4, 4)


def test_all_record_counts_for_every_source(gather, db):
    _round(db, "all", "completed", {"results": {"allcon": {"raw_count": 2, "targets": 3}}})
    document = gather.gather_collection(db, load_required_fields(), now=NOW, window_hours=30)
    assert (_entry(document, "allcon")["listed"], _entry(document, "allcon")["stored"]) == (3, 2)


def test_required_fields_come_from_declaration(gather, db):
    declaration = {name: SourceFields(required=("zzz",)) for name in SOURCE_REGISTRY}
    db["raw_allcon"].insert_one(
        {"source_native_id": "1", "zzz": "x", "last_seen_at": NOW, "first_collected_at": NOW}
    )
    _round(db, "allcon", "completed", {"raw_count": 1, "targets": 1})
    entry = _entry(gather.gather_collection(db, declaration, now=NOW, window_hours=30), "allcon")
    assert entry["required_fields"] == ["zzz"]
    assert entry["filled"] == {"zzz": 1}


def test_freshness_lag_from_posted_field(gather, db):
    db["raw_bokjiro"].insert_one(
        {
            "source_native_id": "1",
            "title": "t",
            "first_registered": "20261107",
            "last_seen_at": NOW,
            "first_collected_at": NOW,
        }
    )
    entry = _entry(
        gather.gather_collection(db, load_required_fields(), now=NOW, window_hours=30),
        "bokjiro",
    )
    # 11-07 00:00 KST = 11-06 15:00 UTC, 수집은 11-08 03:00 UTC.
    assert entry["freshness_lag_hours"] == [36.0]
    assert entry["duplicates"] == 0


def test_output_is_accepted_by_evaluate_pipelines_reader(gather, db, tmp_path):
    evaluate = _load("evaluate_pipelines")
    _round(db, "allcon", "completed", {"raw_count": 2, "targets": 2})
    collection = gather.gather_collection(db, load_required_fields(), now=NOW, window_hours=30)
    path = tmp_path / "c.json"
    gather._write(path, collection)
    evidence = evaluate._collection_evidence(json.loads(path.read_text(encoding="utf-8")))
    assert {o.source for o in evidence} == set(SOURCE_REGISTRY)

    db["search_sync_events"].insert_many(
        [{"_id": "a", "kind": "event"}, {"_id": "__revision__", "revision": 1}]
    )
    index = evaluate._indexing_evidence(gather.gather_indexing(db, 1))
    assert (index.collected, index.indexed, list(index.lag_minutes)) == (1, 1, [])


def test_main_writes_file_and_dry_run_writes_nothing(gather, db, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(gather, "get_batch_db", lambda: db)
    out = tmp_path / "obs" / "collection.json"
    assert gather.main(["--pipeline", "collection", "--output", str(out), "--dry-run"]) == 0
    assert not out.exists() and not out.parent.exists()
    assert str(out) in capsys.readouterr().out
    assert gather.main(["--pipeline", "collection", "--output", str(out)]) == 0
    assert "sources" in json.loads(out.read_text(encoding="utf-8"))


def test_indexing_main_uses_injected_counter(gather, db, monkeypatch, tmp_path):
    monkeypatch.setattr(gather, "get_batch_db", lambda: db)
    out = tmp_path / "i.json"
    assert (
        gather.main(["--pipeline", "indexing", "--output", str(out)], index_counter=lambda: 3) == 0
    )
    assert json.loads(out.read_text(encoding="utf-8"))["index"]["indexed"] == 3
