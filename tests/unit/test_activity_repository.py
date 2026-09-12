"""
ActivityRepository(src/common/repositories/activity_repository.py) typed 조회 최소 테스트.

upsert/find/delete의 기본 동작은 tests/api/test_activities.py가 HTTP 계약을 통해 이미 검증하므로,
여기서는 이번에 추가된 find_many_typed()/find_by_id_typed()(CommonActivity 변환)만 다룬다.
"""

import mongomock
import pytest

from src.common.dto.common_activity import (
    ApplicationInfo,
    BenefitItem,
    CommonActivity,
    EligibilityCondition,
    EligibilityRule,
    EligibilityRuleGroup,
    OrganizationInfo,
)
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


def test_refinement_fields_default_to_unset_before_any_refinement_batch_runs(db):
    """REQ-F-008 정제 필드는 수집 시점엔 채워지지 않는다 — typed 조회 시 예외 없이 기본값
    (None/빈 리스트)으로 나와야 한다."""
    repo = ActivityRepository(db)
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))

    dto = repo.find_by_id_typed(activity_id)
    assert dto.organization is None
    assert dto.application is None
    assert dto.benefits == []
    assert dto.regions == []
    assert dto.tags == []
    assert dto.status is None
    assert dto.refinement_confidence is None
    assert dto.refined_at is None


def test_apply_refinement_sets_nested_fields_and_round_trips_as_dataclasses(db):
    repo = ActivityRepository(db)
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))
    opportunity_id = f"{SAMPLE_ACTIVITY['source']}:{SAMPLE_ACTIVITY['source_native_id']}"

    updated = repo.apply_refinement(
        opportunity_id,
        organization=OrganizationInfo(name="주최기관", evidence="organization: 주최기관"),
        application=ApplicationInfo(start_date="2026-01-01", deadline="2026-02-01", url="https://x", evidence="e"),
        benefits=[BenefitItem(type="상금", amount="100만원", evidence="award: 100만원")],
        regions=["서울", "경기"],
        tags=["IT", "대학생"],
        status="OPEN",
        confidence=0.85,
    )
    assert updated is True

    dto = repo.find_by_id_typed(activity_id)
    assert dto.organization == OrganizationInfo(name="주최기관", evidence="organization: 주최기관")
    assert dto.application is not None and dto.application.deadline == "2026-02-01"
    assert len(dto.benefits) == 1 and dto.benefits[0].amount == "100만원"
    assert dto.regions == ["서울", "경기"]
    assert dto.tags == ["IT", "대학생"]
    assert dto.status == "OPEN"
    assert dto.refinement_confidence == 0.85
    assert dto.refined_at is not None


def test_apply_refinement_returns_false_when_opportunity_id_not_found(db):
    repo = ActivityRepository(db)

    updated = repo.apply_refinement(
        "linkareer:no-such-id",
        organization=None,
        application=None,
        benefits=[],
        regions=[],
        tags=[],
        status=None,
        confidence=0.0,
    )

    assert updated is False


def test_apply_refinement_with_none_organization_and_application_stores_null(db):
    """AI가 값을 못 찾은 경우(None) — 이전 정제 결과가 있어도 이번 결과로 덮어써야 한다(재정제
    시 stale 값이 남지 않도록)."""
    repo = ActivityRepository(db)
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))
    opportunity_id = f"{SAMPLE_ACTIVITY['source']}:{SAMPLE_ACTIVITY['source_native_id']}"
    repo.apply_refinement(
        opportunity_id,
        organization=OrganizationInfo(name="구버전", evidence="e"),
        application=None,
        benefits=[],
        regions=[],
        tags=[],
        status="OPEN",
        confidence=0.9,
    )

    repo.apply_refinement(
        opportunity_id,
        organization=None,
        application=None,
        benefits=[],
        regions=[],
        tags=[],
        status=None,
        confidence=0.0,
    )

    dto = repo.find_by_id_typed(activity_id)
    assert dto.organization is None
    assert dto.status is None


def test_apply_category_updates_category_and_audit_fields(db):
    repo = ActivityRepository(db)
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))
    opportunity_id = f"{SAMPLE_ACTIVITY['source']}:{SAMPLE_ACTIVITY['source_native_id']}"

    updated = repo.apply_category(opportunity_id, category="startup-support", confidence=0.9)

    assert updated is True
    dto = repo.find_by_id_typed(activity_id)
    assert dto.category == "startup-support"
    assert dto.category_confidence == 0.9
    assert dto.category_classified_at is not None


def test_apply_category_returns_false_when_opportunity_id_not_found(db):
    repo = ActivityRepository(db)

    updated = repo.apply_category("linkareer:no-such-id", category="contest", confidence=1.0)

    assert updated is False


def test_apply_eligibility_rule_round_trips_nested_groups_and_conditions(db):
    repo = ActivityRepository(db)
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))
    opportunity_id = f"{SAMPLE_ACTIVITY['source']}:{SAMPLE_ACTIVITY['source_native_id']}"
    rule = EligibilityRule(
        groups=[
            EligibilityRuleGroup(
                conditions=[
                    EligibilityCondition(field="age", operator="BETWEEN", value=[19, 39], negate=False, evidence="e1")
                ]
            )
        ],
        manual_checks=["심사위원 재량"],
    )

    updated = repo.apply_eligibility_rule(opportunity_id, rule=rule, confidence=0.9)

    assert updated is True
    dto = repo.find_by_id_typed(activity_id)
    assert dto.eligibility_rule is not None
    assert dto.eligibility_rule.groups[0].conditions[0].field == "age"
    assert dto.eligibility_rule.groups[0].conditions[0].value == [19, 39]
    assert dto.eligibility_rule.manual_checks == ["심사위원 재량"]
    assert dto.eligibility_confidence == 0.9
    assert dto.eligibility_classified_at is not None


def test_apply_eligibility_rule_with_none_clears_previous_result(db):
    """재정제 시 이전 규칙이 stale하게 남지 않아야 한다 — apply_refinement/apply_category와
    동일한 원칙."""
    repo = ActivityRepository(db)
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))
    opportunity_id = f"{SAMPLE_ACTIVITY['source']}:{SAMPLE_ACTIVITY['source_native_id']}"
    repo.apply_eligibility_rule(
        opportunity_id,
        rule=EligibilityRule(groups=[], manual_checks=["구버전"]),
        confidence=0.5,
    )

    repo.apply_eligibility_rule(opportunity_id, rule=None, confidence=0.0)

    dto = repo.find_by_id_typed(activity_id)
    assert dto.eligibility_rule is None


def test_apply_eligibility_rule_returns_false_when_opportunity_id_not_found(db):
    repo = ActivityRepository(db)

    updated = repo.apply_eligibility_rule("linkareer:no-such-id", rule=None, confidence=0.0)

    assert updated is False


def test_eligibility_rule_defaults_to_none_before_structuring(db):
    repo = ActivityRepository(db)
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))

    dto = repo.find_by_id_typed(activity_id)

    assert dto.eligibility_rule is None
    assert dto.eligibility_confidence is None
    assert dto.eligibility_classified_at is None


def test_category_audit_fields_default_to_none_before_reclassification(db):
    repo = ActivityRepository(db)
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))

    dto = repo.find_by_id_typed(activity_id)

    assert dto.category_confidence is None
    assert dto.category_classified_at is None
