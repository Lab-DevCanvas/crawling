"""
`src/api/presenters/crawl_job_presenter.py`(MongoDB 문서 → `/crawl-jobs` 응답 모델 변환) 단위 테스트.

presenter는 순수 함수라 FastAPI 앱이나 mongomock 없이 dict만으로 검증한다.
"""

from datetime import UTC, datetime

from bson import ObjectId

from src.api.presenters.crawl_job_presenter import to_crawl_job_read


def _doc(**overrides) -> dict:
    now = datetime(2026, 9, 1, tzinfo=UTC)
    base = {
        "_id": ObjectId(),
        "source": "linkareer",
        "status": "pending",
        "created_at": now,
        "updated_at": now,
    }
    base.update(overrides)
    return base


def test_to_crawl_job_read_converts_object_id_to_string_id():
    doc = _doc()
    read = to_crawl_job_read(doc)
    assert read.id == str(doc["_id"])
    assert read.source == "linkareer"
    assert read.status == "pending"


def test_to_crawl_job_read_leaves_unfinished_job_fields_none():
    read = to_crawl_job_read(_doc())
    assert read.started_at is None
    assert read.finished_at is None
    assert read.result is None
    assert read.error is None


def test_to_crawl_job_read_passes_completed_job_result_through():
    finished = datetime(2026, 9, 1, 1, tzinfo=UTC)
    read = to_crawl_job_read(
        _doc(status="completed", finished_at=finished, result={"linkareer": {"saved": 3}})
    )
    assert read.status == "completed"
    assert read.finished_at == finished
    assert read.result == {"linkareer": {"saved": 3}}


def test_to_crawl_job_read_passes_failure_reason_through():
    read = to_crawl_job_read(_doc(status="failed", error="timeout"))
    assert read.status == "failed"
    assert read.error == "timeout"


def test_to_crawl_job_read_does_not_mutate_input_doc():
    doc = _doc()
    to_crawl_job_read(doc)
    assert "_id" in doc
    assert "id" not in doc
