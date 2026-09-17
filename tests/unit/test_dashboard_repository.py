"""
DashboardRepository(src/common/repositories/dashboard_repository.py) 최소 테스트.

역할/범위: SourceConfigRepository/RawRepository/ActivityRepository를 조합한 소스별 운영 상태
집계(REQ-F-026)가 실제로 각 소스의 raw/common 건수, 마지막 수집 시각, 마지막 crawl job 상태를
올바르게 계산하는지 확인한다.
"""

from datetime import datetime, timedelta, timezone

import mongomock
import pytest

from src.common.repositories.activity_repository import ActivityRepository
from src.common.repositories.dashboard_repository import DashboardRepository
from src.common.repositories.raw_repository import RawRepository
from src.common.repositories.source_config_repository import SourceConfigRepository

SAMPLE_SOURCE_CONFIG_FIELDS = {
    "name": "링커리어",
    "collection_type": "API",
    "base_url": "https://example.com",
    "schedule": "0 3,9 * * *",
    "rate_limit": 1.0,
}


@pytest.fixture
def db():
    return mongomock.MongoClient()["test_dashboard_repository"]


def _sample_activity(source: str, native_id: str) -> dict:
    return {
        "source": source,
        "source_native_id": native_id,
        "title": f"{source}-{native_id}",
        "detail_url": f"https://example.com/{source}/{native_id}",
        "category": "CONTEST",
        "period_status": "OPEN",
        "merged_into": None,
    }


def test_source_summary_defaults_when_nothing_collected(db):
    """아직 아무것도 수집/등록되지 않은 소스 — enabled는 True(기존 원칙), 나머지는 0/None."""
    repo = DashboardRepository(db)
    summary = repo.source_summary("linkareer")

    assert summary["source"] == "linkareer"
    assert summary["enabled"] is True
    assert summary["policy_status"] is None
    assert summary["raw_count"] == 0
    assert summary["common_count"] == 0
    assert summary["last_collected_at"] is None
    assert summary["last_crawl_job_status"] is None


def test_source_summary_reflects_source_config(db):
    SourceConfigRepository(db).upsert("linkareer", dict(SAMPLE_SOURCE_CONFIG_FIELDS))
    SourceConfigRepository(db).set_policy_status("linkareer", "APPROVED")
    SourceConfigRepository(db).set_enabled("linkareer", True)

    summary = DashboardRepository(db).source_summary("linkareer")

    assert summary["enabled"] is True
    assert summary["policy_status"] == "APPROVED"


def test_source_summary_counts_raw_and_common_and_last_collected_at(db):
    raw_repo = RawRepository(db, "linkareer")
    raw_repo.upsert_one({"activity_id": "1", "title": "t1", "detail_url": "https://x/1"})
    raw_repo.upsert_one({"activity_id": "2", "title": "t2", "detail_url": "https://x/2"})

    ActivityRepository(db).upsert_one(_sample_activity("linkareer", "1"))

    summary = DashboardRepository(db).source_summary("linkareer")

    assert summary["raw_count"] == 2
    assert summary["common_count"] == 1
    assert summary["last_collected_at"] is not None


def test_source_summary_last_crawl_job_status_matches_source_or_all(db):
    now = datetime.now(timezone.utc)
    db["crawl_jobs"].insert_one(
        {"source": "linkareer", "status": "completed", "created_at": now - timedelta(minutes=10)}
    )
    db["crawl_jobs"].insert_one({"source": "all", "status": "failed", "created_at": now})

    summary = DashboardRepository(db).source_summary("linkareer")

    # "all" job이 더 최근이므로 그게 반영돼야 한다 — "이 소스가 포함된 가장 최근 작업"
    assert summary["last_crawl_job_status"] == "failed"


def test_source_summary_ignores_crawl_jobs_of_other_sources(db):
    now = datetime.now(timezone.utc)
    db["crawl_jobs"].insert_one({"source": "youthcenter", "status": "completed", "created_at": now})

    summary = DashboardRepository(db).source_summary("linkareer")

    assert summary["last_crawl_job_status"] is None


def test_all_summaries_preserves_given_order(db):
    summaries = DashboardRepository(db).all_summaries(["linkareer", "bokjiro"])
    assert [s["source"] for s in summaries] == ["linkareer", "bokjiro"]
