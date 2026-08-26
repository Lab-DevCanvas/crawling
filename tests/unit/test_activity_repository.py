"""
ActivityRepository(src/common/repositories/activity_repository.py) typed 조회 최소 테스트.

upsert/find/delete의 기본 동작은 tests/api/test_activities.py가 HTTP 계약을 통해 이미 검증하므로,
여기서는 이번에 추가된 find_many_typed()/find_by_id_typed()(CommonActivity 변환)만 다룬다.
"""

import mongomock
import pytest

from src.common.dto.common_activity import CommonActivity
from src.common.repositories.activity_repository import ActivityRepository

SAMPLE_ACTIVITY = {
    "title": "테스트 공모전",
    "source": "linkareer",
    "source_native_id": "12345",
    "category": "contest",
    "detail_url": "https://example.com/12345",
    "summary": "테스트용 요약",
    "period_status": "ongoing",
    "period_start": None,
    "period_end": "2026-12-31",
    "raw_period_text": None,
}


@pytest.fixture
def db():
    return mongomock.MongoClient()["taco_infocroll_test"]


def test_find_many_typed_returns_common_activity_dataclass(db):
    repo = ActivityRepository(db)
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))

    items, total = repo.find_many_typed(source="linkareer")

    assert total == 1
    assert isinstance(items[0], CommonActivity)
    assert items[0].source_native_id == "12345"
    assert items[0].first_collected_at is not None
    assert repo.find_by_id_typed(activity_id).title == "테스트 공모전"


def test_find_by_id_typed_returns_none_for_missing_id(db):
    repo = ActivityRepository(db)
    assert repo.find_by_id_typed("000000000000000000000000") is None
