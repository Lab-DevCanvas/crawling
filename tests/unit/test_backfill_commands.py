"""기존 공고 보충 CLI의 미리보기, 부분 실패 및 재실행을 가짜 DB로 검증한다."""

import json
from datetime import UTC, datetime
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


def _policy(key: str, organization: str, region: str, day: int, merged_into: str | None = None):
    return {
        "opportunity_id": f"youthcenter:{key}",
        "source": "youthcenter",
        "source_native_id": key,
        "title": "전세보증금반환보증 보증료 지원사업",
        "category": "youth-policy",
        "period_end": "2026-12-31",
        "first_collected_at": datetime(2026, 12, day, tzinfo=UTC),
        "organization": {"name": organization},
        "regions": [region],
        "merged_into": merged_into,
    }


def test_repost_command_releases_wrong_merges_and_merges_what_is_left(db, capsys):
    db.common_activities.insert_many(
        [
            _policy("1", "충청남도 도시건축과", "CHUNGNAM", 1),
            _policy("2", "경상북도", "GYEONGBUK", 2, merged_into="youthcenter:1"),
            _policy("3", "경상북도 지방정부전략국", "GYEONGBUK", 3, merged_into="youthcenter:1"),
        ]
    )

    def roots():
        return {d["source_native_id"]: d.get("merged_into") for d in db.common_activities.find()}

    before = roots()
    assert reposts.main(["--dry-run", "--source", "youthcenter"]) == 0
    assert roots() == before
    assert json.loads(capsys.readouterr().out)["would_release"] == 2

    assert reposts.main(["--source", "youthcenter"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert (result["released"], result["merged"]) == (2, 1)
    assert roots() == {"1": None, "2": None, "3": "youthcenter:2"}

    assert reposts.main(["--source", "youthcenter"]) == 0
    assert json.loads(capsys.readouterr().out)["merged"] == 0


def test_a_repost_that_could_not_be_merged_fails_the_command(db, monkeypatch):
    db.common_activities.insert_many([_policy(str(i), "경상북도", "GYEONGBUK", i) for i in (1, 2)])
    monkeypatch.setattr(reposts.ActivityRepository, "merge_documents", lambda *a, **k: False)

    assert reposts.main(["--source", "youthcenter"]) == 1
