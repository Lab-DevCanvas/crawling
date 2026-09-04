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


def test_opportunity_id_is_derived_from_source_and_native_id(db):
    """opportunity_id는 입력에 없어도 source+source_native_id로 서버가 계산해 채운다
    (Opportunity Collector 요구사항정의서 0단계 기반계약 정렬, logs/opportunity-collector.md 참고)."""
    repo = ActivityRepository(db)
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))

    dto = repo.find_by_id_typed(activity_id)
    assert dto.opportunity_id == "linkareer:12345"


def test_opportunity_id_ignores_client_supplied_value(db):
    """PUT /activities로 클라이언트가 임의의 opportunity_id를 실어 보내도 서버가 항상
    source+source_native_id로 재계산해 덮어쓴다(신뢰할 수 없는 클라이언트 입력을 그대로 저장하지
    않기 위함)."""
    repo = ActivityRepository(db)
    tampered = {**SAMPLE_ACTIVITY, "opportunity_id": "attacker:injected"}
    activity_id = repo.upsert_one(tampered)

    dto = repo.find_by_id_typed(activity_id)
    assert dto.opportunity_id == "linkareer:12345"


def test_find_by_id_typed_returns_none_for_missing_id(db):
    repo = ActivityRepository(db)
    assert repo.find_by_id_typed("000000000000000000000000") is None


def test_also_available_on_defaults_to_empty_list_when_not_stored(db):
    """정규화 함수가 아직 also_available_on을 채우지 않는 소스(현재 11개 전부)의 문서를 typed로
    읽어도 예외 없이 빈 리스트로 채워져야 한다 — 매칭 로직은 다음 라운드 작업(CommonActivity
    docstring 참고)."""
    repo = ActivityRepository(db)
    repo.upsert_one(dict(SAMPLE_ACTIVITY))

    items, _ = repo.find_many_typed(source="linkareer")
    assert items[0].also_available_on == []


def test_also_available_on_round_trips_as_cross_source_ref(db):
    repo = ActivityRepository(db)
    with_cross_source = {
        **SAMPLE_ACTIVITY,
        "also_available_on": [
            {"source": "campuspick", "source_native_id": "999", "detail_url": "https://campuspick.example/999"}
        ],
    }
    activity_id = repo.upsert_one(with_cross_source)

    dto = repo.find_by_id_typed(activity_id)
    assert len(dto.also_available_on) == 1
    ref = dto.also_available_on[0]
    assert ref.source == "campuspick"
    assert ref.source_native_id == "999"
    assert ref.detail_url == "https://campuspick.example/999"
