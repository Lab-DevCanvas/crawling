"""
CrawlJobRepository(src/infra/repositories/crawl_job_repository.py) 최소 테스트 — mongomock으로
검증한다. 역할/범위: 생성 시 "pending" 상태로 시작하는지, running/completed/failed 상태 전이가
필요한 필드(started_at/finished_at/result/error)를 올바르게 채우는지 확인한다.
"""

import mongomock
import pytest

from src.infra.repositories.crawl_job_repository import CrawlJobRepository


@pytest.fixture
def db():
    return mongomock.MongoClient()["test_crawl_job_repository"]


def test_create_starts_as_pending(db):
    repo = CrawlJobRepository(db)
    job_id = repo.create("linkareer")

    doc = repo.find_by_id(job_id)
    assert doc is not None
    assert doc["source"] == "linkareer"
    assert doc["status"] == "pending"
    assert doc["started_at"] is None
    assert doc["finished_at"] is None
    assert doc["result"] is None
    assert doc["error"] is None


def test_mark_running_then_completed(db):
    repo = CrawlJobRepository(db)
    job_id = repo.create("all")

    repo.mark_running(job_id)
    running = repo.find_by_id(job_id)
    assert running["status"] == "running"
    assert running["started_at"] is not None

    repo.mark_completed(job_id, {"linkareer": {"item_count": 3}})
    completed = repo.find_by_id(job_id)
    assert completed["status"] == "completed"
    assert completed["result"] == {"linkareer": {"item_count": 3}}
    assert completed["finished_at"] is not None


def test_mark_failed_records_error(db):
    repo = CrawlJobRepository(db)
    job_id = repo.create("bokjiro")

    repo.mark_running(job_id)
    repo.mark_failed(job_id, "network timeout")

    doc = repo.find_by_id(job_id)
    assert doc["status"] == "failed"
    assert doc["error"] == "network timeout"
    assert doc["finished_at"] is not None


def test_find_by_id_returns_none_for_missing_or_invalid_id(db):
    repo = CrawlJobRepository(db)
    assert repo.find_by_id("000000000000000000000000") is None
    assert repo.find_by_id("not-an-object-id") is None


def test_find_active_by_source_finds_pending_and_running_but_not_finished(db):
    repo = CrawlJobRepository(db)

    pending_id = repo.create("linkareer")
    assert repo.find_active_by_source("linkareer") is not None

    repo.mark_running(pending_id)
    assert repo.find_active_by_source("linkareer") is not None

    repo.mark_completed(pending_id, {"item_count": 1})
    assert repo.find_active_by_source("linkareer") is None


def test_find_active_by_source_ignores_other_sources(db):
    repo = CrawlJobRepository(db)
    repo.create("linkareer")
    assert repo.find_active_by_source("bokjiro") is None


def test_job_history_expires_after_the_retention_period():
    """작업 이력은 실행 로그와 같이 1개월만 둔다."""
    import mongomock

    from src.infra.repositories.crawl_job_repository import CrawlJobRepository

    db = mongomock.MongoClient().db
    db["crawl_jobs"].create_index("created_at", name="idx_created_at")

    CrawlJobRepository(db)

    index = db["crawl_jobs"].index_information()["idx_created_at"]
    assert index["expireAfterSeconds"] == 30 * 86400
