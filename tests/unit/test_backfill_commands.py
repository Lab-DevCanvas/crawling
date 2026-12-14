"""기존 공고 보충 CLI의 미리보기, 부분 실패 및 재실행을 가짜 DB로 검증한다."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import mongomock
import pytest

from scripts import backfill_detail_text_summaries as bodies
from scripts import backfill_saramin_origin_links as origins
from scripts import backfill_youthcenter_detail_urls as youth
from scripts import merge_same_source_reposts as reposts


@pytest.fixture
def db(monkeypatch):
    database = mongomock.MongoClient().db
    for cli in (bodies, origins, youth, reposts):
        monkeypatch.setattr(cli, "get_batch_db", lambda: database)
        monkeypatch.setattr(cli, "load_env_file", lambda: None)
    return database


def test_body_preview_and_partial_failure(db, monkeypatch, capsys):
    for key in ["1", "2"]:
        db.raw_saramin.insert_one({"source_native_id": key, "source_job_id": key})
        db.common_activities.insert_one(
            {"source": "saramin", "source_native_id": key, "summary": "회사"}
        )

    def fetch(item):
        if item["source_job_id"] == "2":
            raise ValueError("private")
        return {"detail_text": "상세요강", "body_image_urls": ["https://example.org/image"]}

    monkeypatch.setitem(
        bodies._SOURCES, "saramin", (lambda: SimpleNamespace(_fetch_detail=fetch), "source_job_id")
    )
    args = ["--source", "saramin", "--delay", "0"]
    assert bodies.main([*args, "--dry-run"]) == 0
    assert db.raw_saramin.count_documents({"detail_text": {"$exists": True}}) == 0
    assert bodies.main(args) == 0
    assert db.raw_saramin.find_one({"source_native_id": "1"})["body_image_urls"] == [
        "https://example.org/image"
    ]
    assert db.common_activities.find_one({"source_native_id": "1"})["summary"] == "상세요강"
    assert bodies.main(args) == 1
    assert "private" not in capsys.readouterr().out


def test_invalid_backfill_limit_is_rejected(db):
    with pytest.raises(SystemExit):
        bodies.main(["--source", "saramin", "--limit", "0"])


def test_origin_preview_does_not_request_and_apply_is_repeatable(db, monkeypatch):
    db.raw_saramin.insert_one({"source_native_id": "123"})
    fetch = Mock(return_value="html")
    monkeypatch.setattr(origins.client, "fetch_detail_raw", fetch)
    monkeypatch.setattr(origins.parser, "parse_homepage_url", lambda html: "https://example.org")
    assert origins.main(["--dry-run"]) == 0
    fetch.assert_not_called()
    assert origins.main(["--limit", "1"]) == 0
    assert db.raw_saramin.find_one()[origins.FIELD] == "https://example.org"
    assert origins.main([]) == 0
    fetch.assert_called_once_with("123")


def test_youth_migration_preserves_destination(db):
    db.common_activities.insert_one(
        {
            "source": "youthcenter",
            "source_native_id": "123",
            "detail_url": "https://example.org/apply",
        }
    )
    assert youth.main(["--dry-run"]) == 0
    assert "application_url" not in db.common_activities.find_one()
    assert youth.main([]) == 0
    row = db.common_activities.find_one()
    assert row["application_url"] == "https://example.org/apply"
    assert row["detail_url"] == youth.youthcenter_detail_url("123")
    assert youth.main([]) == 0
    assert db.common_activities.find_one() == row


def test_repost_preview_limits_source_and_reports_failed_merges(db, monkeypatch, capsys):
    repo = Mock()
    repo.find_many_typed.return_value = (
        [SimpleNamespace(source=s) for s in ["jobkorea", "saramin"]],
        2,
    )
    monkeypatch.setattr(reposts, "ActivityRepository", lambda _: repo)

    def find(rows):
        assert [row.source for row in rows] == ["jobkorea"]
        return [
            SimpleNamespace(
                primary_opportunity_id="jobkorea:1",
                duplicate_opportunity_id=f"jobkorea:{i}",
                similarity=1.0,
            )
            for i in (2, 3)
        ]

    monkeypatch.setattr(reposts, "find_same_source_repost_candidates", find)
    args = ["--source", "jobkorea"]
    assert reposts.main([*args, "--dry-run"]) == 0
    repo.merge_documents.assert_not_called()
    assert json.loads(capsys.readouterr().out)["would_merge"] == 2
    repo.merge_documents.side_effect = [True, False]
    assert reposts.main(args) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["merged"] == report["failed"] == 1
