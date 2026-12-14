"""지원 URL 보충의 멱등성·실패 복구·원본 보존과 CLI 검증."""

from copy import deepcopy
from unittest.mock import Mock

import mongomock
import pytest

from scripts import backfill_jobkorea_application_urls as cli
from src.core.services.collection.application_url_backfill import backfill_application_urls
from src.core.services.collection.schema_mapping import normalize_item
from src.infra.repositories.activity_repository import ActivityRepository
from src.infra.repositories.raw_repository import RawRepository


@pytest.fixture
def repositories():
    db = mongomock.MongoClient()["application_backfill"]
    raw = RawRepository(db, "jobkorea")
    activities = ActivityRepository(db)
    for native_id, deadline in [("101", "2099-01-01"), ("102", None), ("103", "2000-01-01")]:
        item = {
            "source": "jobkorea",
            "source_job_id": native_id,
            "title": "기존 제목",
            "detail_url": f"https://www.jobkorea.co.kr/recruit/gi_read/{native_id}",
            "deadline": deadline,
        }
        raw.upsert_one(item)
        activities.upsert_one(normalize_item("jobkorea", item))
    return db, raw, activities


def run(repositories, fetch, **kwargs):
    _, raw, activities = repositories
    return backfill_application_urls(
        raw,
        activities,
        fetch,
        source="jobkorea",
        today="2026-12-08",
        include_expired=kwargs.get("include_expired", False),
        after=kwargs.get("after", ""),
        limit=kwargs.get("limit", 100),
        delay=0,
        dry_run=kwargs.get("dry_run", False),
        report=kwargs.get("report", lambda _: None),
    )


def test_dry_run_then_fill_and_idempotent(repositories):
    db, raw, _ = repositories
    old_raw = deepcopy(list(db.raw_jobkorea.find()))
    old_common = deepcopy(list(db.common_activities.find()))
    fetch = Mock(
        side_effect=lambda native_id: "https://example.com/apply" if native_id == "101" else None
    )
    assert run(repositories, fetch, dry_run=True)["filled"] == 1
    assert list(db.raw_jobkorea.find()) == old_raw
    assert list(db.common_activities.find()) == old_common
    assert db.raw_jobkorea_versions.count_documents({}) == 0

    result = run(repositories, fetch)
    assert result["filled"] == 1
    assert result["no_homepage"] == 1
    updated = raw.find_by_native_id("101")
    original = old_raw[0]
    assert updated["title"] == original["title"]
    assert updated["last_seen_at"] == original["last_seen_at"]
    assert updated["first_collected_at"] == original["first_collected_at"]
    assert updated["content_hash"] != original["content_hash"]
    assert updated["version"] == original["version"] + 1
    assert raw.find_versions_by_native_id("101")[0]["content_hash"] == original["content_hash"]
    common = db.common_activities.find_one({"source_native_id": "101"})
    assert common["last_seen_at"] == old_common[0]["last_seen_at"]
    assert common["application_url"] == "https://example.com/apply"
    assert "application_url" not in raw.find_by_native_id("103")

    fetch.reset_mock()
    assert run(repositories, fetch)["filled"] == 0
    fetch.assert_not_called()


def test_failure_remains_retryable_and_partial_write_recovers(repositories, monkeypatch):
    db, raw, activities = repositories
    reports = []
    original = activities.fill_application_url
    monkeypatch.setattr(activities, "fill_application_url", Mock(side_effect=RuntimeError))
    result = run(repositories, lambda _: "https://example.com", report=reports.append)
    assert result["failed"] == 2
    assert reports[0]["error"] == "RuntimeError"
    monkeypatch.setattr(activities, "fill_application_url", original)
    fetch = Mock()
    assert run(repositories, fetch)["filled"] == 2
    fetch.assert_not_called()

    result = run(repositories, Mock(side_effect=RuntimeError), include_expired=True)
    assert result["failed"] == 1
    assert "application_url" not in raw.find_by_native_id("103")


def test_conditional_writes_preserve_existing_values_and_other_sources(repositories):
    db, raw, activities = repositories
    raw.fill_application_url("101", "https://existing.example")
    assert (
        raw.fill_application_url("101", "https://other.example")["application_url"]
        == "https://existing.example"
    )
    raw.fill_application_url("102", None)
    assert raw.fill_application_url("102", "https://other.example")["application_url"] is None
    activities.fill_application_url("jobkorea", "101", "https://existing.example", dry_run=False)
    assert (
        activities.fill_application_url("jobkorea", "101", "https://other.example", dry_run=False)
        == "unchanged"
    )
    assert (
        activities.fill_application_url("saramin", "101", "https://other.example", dry_run=False)
        == "common_missing"
    )
    with pytest.raises(RuntimeError):
        raw.fill_application_url("404", None)


def test_cursor_limit_and_missing_common(repositories):
    db, _, _ = repositories
    db.common_activities.delete_one({"source_native_id": "103"})
    result = run(
        repositories, lambda _: "https://example.com", include_expired=True, after="102", limit=1
    )
    assert result == {
        "scanned": 1,
        "found": 1,
        "no_homepage": 0,
        "failed": 1,
        "filled": 0,
        "after": "103",
        "dry_run": False,
    }


def test_raw_cas_retry_does_not_lose_other_fields(repositories, monkeypatch):
    _, raw, _ = repositories
    original = raw._claim_version_transition
    attempts = []

    def race(item, existing, native_id, content_hash, **kwargs):
        if not attempts:
            attempts.append(True)
            raw._collection.update_one(
                {"source_native_id": native_id}, {"$set": {"company": "새 회사"}}
            )
            return False
        return original(item, existing, native_id, content_hash, **kwargs)

    monkeypatch.setattr(raw, "_claim_version_transition", race)
    assert raw.fill_application_url("101", None)["company"] == "새 회사"
    monkeypatch.setattr(raw, "_claim_version_transition", lambda *a, **kw: False)
    with pytest.raises(RuntimeError, match="경합"):
        raw.fill_application_url("102", None)


def test_cli_preview_and_validation(repositories, monkeypatch, capsys):
    db, _, _ = repositories
    monkeypatch.setattr(cli, "load_env_file", lambda: None)
    monkeypatch.setattr(cli, "get_batch_db", lambda: db)
    monkeypatch.setattr(cli, "fetch_application_url", lambda _: "https://example.com")
    assert cli.main(["--dry-run", "--limit", "1", "--delay", "0"]) == 0
    assert '"dry_run": true' in capsys.readouterr().out
    monkeypatch.setattr(cli, "fetch_application_url", Mock(side_effect=RuntimeError))
    assert cli.main(["--limit", "1", "--delay", "0"]) == 1
    for args in [["--limit", "0"], ["--delay", "-1"], ["--delay", "nan"]]:
        with pytest.raises(SystemExit):
            cli.main(args)


def test_fetch_uses_fixed_origin_and_checks_id(monkeypatch):
    html = (cli.CRAWLING_ROOT / "tests/fixtures/jobkorea_homepage.html").read_text(encoding="utf-8")
    fetch = Mock(return_value=html)
    monkeypatch.setattr(cli, "fetch_detail_raw", fetch)
    assert cli.fetch_application_url("50498095") == "https://dbgroup.recruiter.co.kr"
    assert fetch.call_args.args == ("https://www.jobkorea.co.kr/recruit/gi_read/50498095",)
    for bad in ["https://internal", "../123", "１２３"]:
        with pytest.raises(ValueError):
            cli.fetch_application_url(bad)


def test_api_dto_and_canonical_url(repositories):
    from dataclasses import asdict

    from src.api.schemas.activity import ActivityRead
    from src.infra.repositories.activity_dto_mapper import to_dto

    db, _, activities = repositories
    item = {"source_job_id": "101", "application_url": "https://example.com", "title": "제목"}
    activities.upsert_one(normalize_item("jobkorea", item))
    doc = db.common_activities.find_one({"source_native_id": "101"})
    dto = to_dto(doc)
    assert dto.application_url == "https://example.com"
    assert ActivityRead(**asdict(dto), id=str(doc["_id"])).application_url == "https://example.com"
