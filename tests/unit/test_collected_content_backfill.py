"""본문 보충의 미리보기·재실행·부분 실패 복구와 저장 이력 보존을 검증한다."""

from copy import deepcopy
from unittest.mock import Mock

import mongomock
import pytest

from scripts import backfill_collected_content as cli
from src.core.services.collection.collected_content_backfill import backfill_collected_content
from src.core.services.collection.schema_mapping import normalize_item
from src.infra.repositories.activity_repository import ActivityRepository
from src.infra.repositories.raw_repository import RawRepository


@pytest.fixture
def repos():
    db = mongomock.MongoClient()["content_backfill"]
    raw = RawRepository(db, "jobkorea")
    activities = ActivityRepository(db)
    item = {
        "source": "jobkorea",
        "source_job_id": "123",
        "title": "채용",
        "company": "기존 기업",
        "deadline": None,
    }
    raw.upsert_one(item)
    common = normalize_item("jobkorea", item)
    common.pop("collected_content")
    activities.upsert_one(common)
    db.common_activities.update_one(
        {}, {"$set": {"tags": ["AI 결과"], "refinement_confidence": 0.9}}
    )
    return db, raw, activities


def run(repos, fetch=None, **kwargs):
    return backfill_collected_content(
        "jobkorea",
        repos[1],
        repos[2],
        fetch,
        after=kwargs.get("after", ""),
        limit=100,
        delay=0,
        dry_run=kwargs.get("dry_run", False),
        report=kwargs.get("report", lambda _: None),
    )


def test_preview_then_fill_preserves_history_timestamps_and_ai(repos):
    db, raw, _ = repos
    before_raw = deepcopy(raw.find_by_native_id("123"))
    before_common = deepcopy(db.common_activities.find_one())
    fetch = Mock(
        return_value={
            "company": "덮어쓰지 않는다",
            "deadline": "2098-01-01",
            "location": "서울",
            "positions": [{"title": "개발", "experience": "경력 3년 이상"}],
            "position_count": 1,
        }
    )
    assert run(repos, fetch, dry_run=True)["filled"] == 1
    assert raw.find_by_native_id("123") == before_raw
    assert db.common_activities.find_one() == before_common
    assert run(repos, fetch)["filled"] == 1
    updated = raw.find_by_native_id("123")
    common = db.common_activities.find_one()
    assert updated["company"] == "기존 기업"
    assert updated["version"] == before_raw["version"] + 1
    assert updated["last_seen_at"] == before_raw["last_seen_at"]
    assert raw.find_versions_by_native_id("123")[0]["content_hash"] == before_raw["content_hash"]
    assert common["period_end"] == "2098-01-01"
    assert common["tags"] == ["AI 결과"]
    assert common["refinement_confidence"] == 0.9
    assert common["last_seen_at"] == before_common["last_seen_at"]
    assert common["collected_content"]["facts"][-1]["value"] == "전체 1개 · 상세 1개 수집"
    fetch.reset_mock()
    assert run(repos, fetch)["filled"] == 0
    fetch.assert_not_called()
    assert raw.find_by_native_id("123")["version"] == updated["version"]


def test_partial_write_retry_and_fetch_failure(repos, monkeypatch):
    db, raw, activities = repos
    original = activities.fill_collected_content
    monkeypatch.setattr(activities, "fill_collected_content", Mock(side_effect=RuntimeError))
    assert run(repos, lambda _: {"detail_text": "본문"})["failed"] == 1
    assert raw.find_by_native_id("123")["detail_text"] == "본문"
    monkeypatch.setattr(activities, "fill_collected_content", original)
    fetch = Mock(side_effect=AssertionError)
    assert run(repos, fetch)["filled"] == 1
    fetch.assert_not_called()
    db.raw_jobkorea.update_one({}, {"$unset": {"detail_text": ""}})
    assert run(repos, Mock(side_effect=RuntimeError))["failed"] == 1


def test_missing_common_and_meta_patch_rejected(repos):
    db, raw, _ = repos
    with pytest.raises(ValueError):
        raw.fill_missing_details("123", {"source": "other"})
    with pytest.raises(RuntimeError):
        raw.fill_missing_details("999", {"location": "서울"})
    db.common_activities.delete_many({})
    assert run(repos)["failed"] == 1
    assert run(repos, after="999")["scanned"] == 0


def test_cli_defaults_to_preview(repos, monkeypatch):
    db, _, _ = repos
    monkeypatch.setattr(cli, "load_env_file", lambda: None)
    monkeypatch.setattr(cli, "get_batch_db", lambda: db)
    monkeypatch.setattr(cli, "fetch_detail", lambda *_: {"detail_text": "본문"})
    before = deepcopy(db.raw_jobkorea.find_one())
    assert cli.main(["--source", "jobkorea"]) == 0
    assert db.raw_jobkorea.find_one() == before
    assert cli.main(["--source", "jobkorea", "--apply"]) == 0
    assert db.raw_jobkorea.find_one()["detail_text"] == "본문"


@pytest.mark.parametrize(
    "args", [["--limit", "0"], ["--delay", "nan"], ["--delay", "-1"], ["--apply", "--dry-run"]]
)
def test_cli_rejects_invalid_options(args):
    with pytest.raises(SystemExit):
        cli.main(["--source", "jobkorea", *args])


def test_youthcenter_stored_range_fills_only_unknown_period():
    db = mongomock.MongoClient()["youth_period"]
    raw = RawRepository(db, "youthcenter")
    activities = ActivityRepository(db)
    item = {
        "source": "youthcenter",
        "policy_id": "1",
        "title": "사업",
        "period_status": "unknown",
        "period_basis": "no_period_data",
        "raw_period_text": "2026-01-01~2098-12-31",
    }
    raw.upsert_one(item)
    activities.upsert_one(normalize_item("youthcenter", item))
    result = backfill_collected_content(
        "youthcenter",
        raw,
        activities,
        None,
        after="",
        limit=5,
        delay=0,
        dry_run=False,
        report=lambda _: None,
    )
    assert result["filled"] == 1
    assert raw.find_by_native_id("1")["period_end"] == "2098-12-31"
    assert db.common_activities.find_one()["period_end"] == "2098-12-31"


def test_activity_only_backfill_is_offline_and_repeatable(repos, monkeypatch):
    db, _, repo = repos
    db.common_activities.update_one(
        {},
        {
            "$set": {
                "collected_content": {
                    "description": "근무지: 경기 수원시\n근무형태: 재택",
                    "facts": [],
                }
            }
        },
    )
    monkeypatch.setattr(cli, "get_batch_db", lambda: db)
    monkeypatch.setattr(cli, "load_env_file", lambda: None)
    args = ["--activity-only", "--source", "all"]
    before = db.common_activities.find_one()
    assert cli.main(args) == 0
    assert before == db.common_activities.find_one()
    assert cli.main([*args, "--apply"]) == 0
    content = db.common_activities.find_one()["collected_content"]
    assert content == before["collected_content"] | {
        "activity_regions": ["GYEONGGI"],
        "activity_mode": "ONLINE",
    }
    assert not repo._save_activity_fields(before, {"collected_content.activity_mode": "HYBRID"})
    assert not repo.backfill_activity_fields("jobkorea", after="", limit=1, dry_run=True).get(
        "would_fill"
    )
    with pytest.raises(SystemExit):
        cli.main(["--source", "all", "--apply"])
