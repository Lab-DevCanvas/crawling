"""
ActivityRepository(src/infra/repositories/activity_repository.py) typed 조회 최소 테스트.

upsert/find/delete의 기본 동작은 tests/api/test_activities.py가 HTTP 계약을 통해 이미 검증하므로,
여기서는 find_many_typed()/find_by_id_typed()(CommonActivity 변환)와 정제·병합 쓰기 경로를 다룬다.
호출은 전부 `ActivityRepository`를 통해서만 한다 — 내부가 책임별 모듈로 나뉘어 있어도 호출자가
보는 계약은 이 클래스 하나라는 것을 이 테스트가 함께 고정한다.
"""

import datetime

import mongomock
import pytest

from src.core.types.persistence.common_activity import (
    ApplicationInfo,
    BenefitItem,
    CommonActivity,
    EligibilityCondition,
    EligibilityRule,
    EligibilityRuleGroup,
    OrganizationInfo,
)
from src.infra.repositories import activity_dto_mapper, activity_repository
from src.infra.repositories.activity_repository import ActivityRepository

SAMPLE_ACTIVITY = {
    "title": "테스트 공모전",
    "source": "linkareer",
    "source_native_id": "12345",
    "category": "contest",
    "detail_url": "https://example.com/12345",
    "summary": "테스트용 요약",
    "period_status": "ongoing",
    "period_start": None,
    "period_end": "2099-12-31",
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
    (소스 무관 단일 안정 식별자 — src/core/types/persistence/common_activity.py 참고)."""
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
    """정규화 함수가 아직 also_available_on을 채우지 않는 소스(현재 등록된 전부)의 문서를 typed로
    읽어도 예외 없이 빈 리스트로 채워져야 한다 — 이 필드는 정제 배치의 중복 병합만 채운다
    (CommonActivity docstring 참고)."""
    repo = ActivityRepository(db)
    repo.upsert_one(dict(SAMPLE_ACTIVITY))

    items, _ = repo.find_many_typed(source="linkareer")
    assert items[0].also_available_on == []


def test_also_available_on_round_trips_as_cross_source_ref(db):
    repo = ActivityRepository(db)
    with_cross_source = {
        **SAMPLE_ACTIVITY,
        "also_available_on": [
            {
                "source": "campuspick",
                "source_native_id": "999",
                "detail_url": "https://campuspick.example/999",
            }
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
    """정제 필드는 수집 시점엔 채워지지 않는다 — typed 조회 시 예외 없이 기본값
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
        application=ApplicationInfo(
            start_date="2026-01-01", deadline="2026-02-01", url="https://x", evidence="e"
        ),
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
                    EligibilityCondition(
                        field="age", operator="BETWEEN", value=[19, 39], negate=False, evidence="e1"
                    )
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


_LINKAREER_ACTIVITY = {
    "title": "2026 AI 아이디어 공모전",
    "source": "linkareer",
    "source_native_id": "111",
    "category": "contest",
    "detail_url": "https://linkareer.example/111",
    "summary": None,
    "period_status": "ongoing",
    "period_start": None,
    "period_end": None,
    "raw_period_text": None,
}
_CAMPUSPICK_ACTIVITY = {
    "title": "2026 AI 아이디어 공모전",
    "source": "campuspick",
    "source_native_id": "222",
    "category": "contest",
    "detail_url": "https://campuspick.example/222",
    "summary": None,
    "period_status": "ongoing",
    "period_start": None,
    "period_end": None,
    "raw_period_text": None,
}


def test_merge_documents_links_cross_source_ref_and_marks_duplicate(db):
    repo = ActivityRepository(db)
    primary_id = repo.upsert_one(dict(_LINKAREER_ACTIVITY))
    repo.upsert_one(dict(_CAMPUSPICK_ACTIVITY))

    merged = repo.merge_documents("linkareer:111", "campuspick:222", confidence=0.95)

    assert merged is True
    primary = repo.find_by_id_typed(primary_id)
    assert len(primary.also_available_on) == 1
    assert primary.also_available_on[0].source == "campuspick"
    assert primary.also_available_on[0].source_native_id == "222"

    duplicate_docs, _ = repo.find_many_typed(source="campuspick", include_merged=True)
    duplicate = duplicate_docs[0]
    assert duplicate.merged_into == "linkareer:111"
    assert duplicate.merge_confidence == 0.95
    assert duplicate.merged_at is not None


def test_merged_document_is_hidden_from_default_find_many(db):
    repo = ActivityRepository(db)
    repo.upsert_one(dict(_LINKAREER_ACTIVITY))
    repo.upsert_one(dict(_CAMPUSPICK_ACTIVITY))
    repo.merge_documents("linkareer:111", "campuspick:222", confidence=0.95)

    items, total = repo.find_many_typed()
    assert total == 1
    assert items[0].source == "linkareer"

    items_with_merged, total_with_merged = repo.find_many_typed(include_merged=True)
    assert total_with_merged == 2


def test_merge_documents_is_idempotent_does_not_duplicate_cross_source_ref(db):
    repo = ActivityRepository(db)
    primary_id = repo.upsert_one(dict(_LINKAREER_ACTIVITY))
    repo.upsert_one(dict(_CAMPUSPICK_ACTIVITY))

    repo.merge_documents("linkareer:111", "campuspick:222", confidence=0.9)
    repo.merge_documents(
        "linkareer:111", "campuspick:222", confidence=0.92
    )  # 재실행(배치 재실행 시나리오)

    primary = repo.find_by_id_typed(primary_id)
    assert len(primary.also_available_on) == 1  # 중복 추가 안 됨


def test_merge_documents_does_not_create_a_chain_when_primary_was_already_absorbed(db):
    """회귀 방지 — (a,b) 병합 후 (b,c) 후보를 나중에 적용할 때 c가 b에 흡수되면 "복제본의
    복제본"이라는 연쇄가 생긴다. b가 이미 a에 흡수된 상태를 감지해 c를 a에 직접 흡수시켜야
    한다(체인 없이 항상 root 하나로 수렴)."""
    repo = ActivityRepository(db)
    a_id = repo.upsert_one({**dict(_LINKAREER_ACTIVITY), "source_native_id": "aaa"})
    repo.upsert_one({**dict(_CAMPUSPICK_ACTIVITY), "source_native_id": "bbb"})
    third = {**dict(_LINKAREER_ACTIVITY), "source": "allcon", "source_native_id": "ccc"}
    repo.upsert_one(third)

    repo.merge_documents("linkareer:aaa", "campuspick:bbb", confidence=0.9)  # a <- b
    merged = repo.merge_documents(
        "campuspick:bbb", "allcon:ccc", confidence=0.9
    )  # b(이미 흡수됨) <- c

    assert merged is True
    all_docs, _ = repo.find_many_typed(include_merged=True)
    c_doc = next(d for d in all_docs if d.source == "allcon")
    assert c_doc.merged_into == "linkareer:aaa"  # b가 아니라 a로 직접 흡수됨(체인 없음)

    a_doc = repo.find_by_id_typed(a_id)
    linked_sources = {ref.source for ref in a_doc.also_available_on}
    assert linked_sources == {"campuspick", "allcon"}  # a가 b, c 둘 다 직접 보유


def test_merge_documents_between_two_already_unified_documents_is_a_noop_success(db):
    repo = ActivityRepository(db)
    repo.upsert_one({**dict(_LINKAREER_ACTIVITY), "source_native_id": "aaa"})
    repo.upsert_one({**dict(_CAMPUSPICK_ACTIVITY), "source_native_id": "bbb"})
    repo.merge_documents("linkareer:aaa", "campuspick:bbb", confidence=0.9)

    # 이미 같은 root(linkareer:aaa)로 병합된 쌍을 다시 병합 시도해도(순서를 바꿔서) 에러 없이
    # 성공(True) 처리돼야 한다 — 할 일이 없을 뿐 실패는 아님.
    result = repo.merge_documents("campuspick:bbb", "linkareer:aaa", confidence=0.95)

    assert result is True
    all_docs, _ = repo.find_many_typed(include_merged=True)
    a_doc = next(d for d in all_docs if d.source == "linkareer")
    assert len(a_doc.also_available_on) == 1  # 중복 추가 안 됨


def test_merge_documents_returns_false_when_either_side_missing(db):
    repo = ActivityRepository(db)
    repo.upsert_one(dict(_LINKAREER_ACTIVITY))

    assert repo.merge_documents("linkareer:111", "campuspick:no-such-id", confidence=0.9) is False
    assert repo.merge_documents("linkareer:no-such-id", "linkareer:111", confidence=0.9) is False


def test_unmerge_document_restores_visibility_and_removes_cross_source_ref(db):
    repo = ActivityRepository(db)
    primary_id = repo.upsert_one(dict(_LINKAREER_ACTIVITY))
    repo.upsert_one(dict(_CAMPUSPICK_ACTIVITY))
    repo.merge_documents("linkareer:111", "campuspick:222", confidence=0.95)

    unmerged = repo.unmerge_document("campuspick:222")

    assert unmerged is True
    primary = repo.find_by_id_typed(primary_id)
    assert primary.also_available_on == []
    items, total = repo.find_many_typed()  # 기본값(include_merged=False)에도 다시 나타나야 함
    assert total == 2
    duplicate_docs, _ = repo.find_many_typed(source="campuspick")
    assert duplicate_docs[0].merged_into is None
    assert duplicate_docs[0].merge_confidence is None
    assert duplicate_docs[0].merged_at is None


def test_unmerge_document_returns_false_when_not_merged(db):
    repo = ActivityRepository(db)
    repo.upsert_one(dict(_LINKAREER_ACTIVITY))

    assert repo.unmerge_document("linkareer:111") is False


def test_unmerge_document_returns_false_when_opportunity_id_not_found(db):
    repo = ActivityRepository(db)

    assert repo.unmerge_document("linkareer:no-such-id") is False


def test_merge_fields_default_to_none_before_any_merge(db):
    repo = ActivityRepository(db)
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))

    dto = repo.find_by_id_typed(activity_id)

    assert dto.merged_into is None
    assert dto.merge_confidence is None
    assert dto.merged_at is None


def test_category_audit_fields_default_to_none_before_reclassification(db):
    repo = ActivityRepository(db)
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))

    dto = repo.find_by_id_typed(activity_id)

    assert dto.category_confidence is None
    assert dto.category_classified_at is None


def test_refinement_version_defaults_to_one_before_any_refinement(db):
    """refinement_version은 다른 정제 필드와 달리 기본값이 None이 아니라 1이다
    (아직 채워진 적 없는 문서라도 doc.get()이 None을 돌려주면 dataclass의 default_factory가
    아니라 default=1이 정확히 적용돼야 한다 — regions/tags에서 겪었던 것과 같은 클래스의 버그를
    미리 막기 위한 회귀 테스트)."""
    repo = ActivityRepository(db)
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))

    dto = repo.find_by_id_typed(activity_id)

    assert dto.refinement_version == 1
    assert dto.refined_from_content_hash is None


def test_apply_refinement_version_updates_hash_and_version(db):
    repo = ActivityRepository(db)
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))
    opportunity_id = f"{SAMPLE_ACTIVITY['source']}:{SAMPLE_ACTIVITY['source_native_id']}"

    updated = repo.apply_refinement_version(
        opportunity_id, content_hash="sha256:abc", version=2, pipeline_version=3
    )

    assert updated is True
    dto = repo.find_by_id_typed(activity_id)
    assert dto.refined_from_content_hash == "sha256:abc"
    assert dto.refinement_version == 2
    # 다음 배치의 스킵 판정이 이 값을 보므로 함께 기록돼야 한다
    # (src/core/services/refinement/versioning.py의 should_skip_refinement()).
    assert dto.refined_by_pipeline_version == 3


def test_apply_refinement_version_returns_false_when_opportunity_id_not_found(db):
    repo = ActivityRepository(db)

    assert (
        repo.apply_refinement_version(
            "linkareer:no-such-id", content_hash="sha256:abc", version=1, pipeline_version=1
        )
        is False
    )


# ── 품질 게이트(publish_status) ─────────────────────────────────────────


def test_publish_status_and_quality_issues_default_before_any_gate_evaluation(db):
    """정제 배치가 아직 한 번도 안 돈 문서는 publish_status가 기본값 PUBLISHED, quality_issues는
    빈 리스트여야 한다("정보가 없다"를 "품질이 나쁘다"로 취급하지 않는다 —
    src/core/services/refinement/quality_gate.py 참고)."""
    repo = ActivityRepository(db)
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))

    dto = repo.find_by_id_typed(activity_id)

    assert dto.publish_status == "PUBLISHED"
    assert dto.quality_issues == []


def test_apply_publish_status_updates_fields(db):
    repo = ActivityRepository(db)
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))
    opportunity_id = f"{SAMPLE_ACTIVITY['source']}:{SAMPLE_ACTIVITY['source_native_id']}"

    updated = repo.apply_publish_status(
        opportunity_id, publish_status="REVIEW_REQUIRED", quality_issues=["low_confidence"]
    )

    assert updated is True
    dto = repo.find_by_id_typed(activity_id)
    assert dto.publish_status == "REVIEW_REQUIRED"
    assert dto.quality_issues == ["low_confidence"]


def test_apply_publish_status_returns_false_when_opportunity_id_not_found(db):
    repo = ActivityRepository(db)

    updated = repo.apply_publish_status(
        "linkareer:no-such-id", publish_status="REVIEW_REQUIRED", quality_issues=[]
    )

    assert updated is False


def test_review_required_activity_is_hidden_from_default_find_many(db):
    repo = ActivityRepository(db)
    repo.upsert_one(dict(SAMPLE_ACTIVITY))
    opportunity_id = f"{SAMPLE_ACTIVITY['source']}:{SAMPLE_ACTIVITY['source_native_id']}"
    repo.apply_publish_status(
        opportunity_id, publish_status="REVIEW_REQUIRED", quality_issues=["low_confidence"]
    )

    items, total = repo.find_many_typed()
    assert total == 0

    items_all, total_all = repo.find_many_typed(include_unpublished=True)
    assert total_all == 1
    assert items_all[0].publish_status == "REVIEW_REQUIRED"


def test_legacy_document_missing_publish_status_field_is_not_hidden(db):
    """핵심 회귀 방지 지점: publish_status 필드 자체가 없는 레거시 문서(이 필드가 생기기 전에
    저장됐거나, 정제 배치를 아직 한 번도 안 거친 문서)는 기본 GET
    /activities(=find_many, include_unpublished=False)에서 숨겨지면 안 된다."""
    repo = ActivityRepository(db)
    legacy_doc = dict(SAMPLE_ACTIVITY)
    db.common_activities.insert_one(
        legacy_doc
    )  # publish_status 필드 자체가 없음(직접 insert, upsert_one 우회)

    items, total = repo.find_many_typed()

    assert total == 1
    assert items[0].publish_status == "PUBLISHED"  # 필드가 없어도 typed 조회 시 기본값으로 채워짐


def test_hidden_activity_is_hidden_from_default_find_many_but_visible_with_include_unpublished(db):
    repo = ActivityRepository(db)
    repo.upsert_one(dict(SAMPLE_ACTIVITY))
    opportunity_id = f"{SAMPLE_ACTIVITY['source']}:{SAMPLE_ACTIVITY['source_native_id']}"
    repo.apply_publish_status(opportunity_id, publish_status="HIDDEN", quality_issues=[])

    items, total = repo.find_many_typed()
    assert total == 0

    items_all, total_all = repo.find_many_typed(include_unpublished=True)
    assert total_all == 1
    assert items_all[0].publish_status == "HIDDEN"


# ── 관리자 품질 검토 화면(publish_status 직접 필터/수동 지정) ──────────────────


def test_find_many_typed_filters_by_publish_status_directly(db):
    """review-queue 화면이 쓰는 필터: publish_status를 직접 지정하면 그 값만 정확히 조회된다
    (include_unpublished의 "PUBLISHED 이외 전부" 노출과는 다른 경로)."""
    repo = ActivityRepository(db)
    repo.upsert_one(dict(SAMPLE_ACTIVITY))
    opportunity_id = f"{SAMPLE_ACTIVITY['source']}:{SAMPLE_ACTIVITY['source_native_id']}"
    repo.apply_publish_status(
        opportunity_id, publish_status="REVIEW_REQUIRED", quality_issues=["low_confidence"]
    )

    other = dict(SAMPLE_ACTIVITY)
    other["source_native_id"] = "99999"
    repo.upsert_one(other)  # publish_status 기본값 PUBLISHED로 남음

    items, total = repo.find_many_typed(publish_status="REVIEW_REQUIRED")

    assert total == 1
    assert items[0].publish_status == "REVIEW_REQUIRED"


def test_find_many_typed_publish_status_filter_excludes_legacy_documents(db):
    """publish_status를 직접 지정하는 필터는(include_unpublished=False 기본 동작과 달리)
    publish_status 필드 자체가 없는 레거시 문서를 자동으로 끼워주지 않는다 — REVIEW_REQUIRED
    만 보고 싶다는 명시적 요청에 정보 없는 문서가 섞이면 안 되기 때문."""
    repo = ActivityRepository(db)
    legacy_doc = dict(SAMPLE_ACTIVITY)
    db.common_activities.insert_one(legacy_doc)  # publish_status 필드 자체가 없음

    items, total = repo.find_many_typed(publish_status="REVIEW_REQUIRED")

    assert total == 0
    assert items == []


def test_set_publish_status_updates_field_by_mongo_id(db):
    repo = ActivityRepository(db)
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))

    updated = repo.set_publish_status(activity_id, publish_status="HIDDEN")

    assert updated is True
    dto = repo.find_by_id_typed(activity_id)
    assert dto.publish_status == "HIDDEN"


def test_set_publish_status_does_not_touch_quality_issues(db):
    """관리자가 상태만 바꿔도 quality_issues(게이트가 남긴 판정 사유)는 감사 기록으로 그대로
    남아야 한다."""
    repo = ActivityRepository(db)
    activity_id = repo.upsert_one(dict(SAMPLE_ACTIVITY))
    opportunity_id = f"{SAMPLE_ACTIVITY['source']}:{SAMPLE_ACTIVITY['source_native_id']}"
    repo.apply_publish_status(
        opportunity_id, publish_status="REVIEW_REQUIRED", quality_issues=["low_confidence"]
    )

    repo.set_publish_status(activity_id, publish_status="PUBLISHED")

    dto = repo.find_by_id_typed(activity_id)
    assert dto.publish_status == "PUBLISHED"
    assert dto.quality_issues == ["low_confidence"]


def test_set_publish_status_returns_false_when_activity_id_not_found(db):
    repo = ActivityRepository(db)

    updated = repo.set_publish_status("000000000000000000000000", publish_status="HIDDEN")

    assert updated is False


def test_set_publish_status_returns_false_when_activity_id_is_not_a_valid_object_id(db):
    repo = ActivityRepository(db)

    updated = repo.set_publish_status("not-an-object-id", publish_status="HIDDEN")

    assert updated is False


# ── 스키마/처리 버전 — 읽기·쓰기 두 경로가 같은 상수를 본다 ────────────────────


def test_typed_read_fills_missing_versions_from_the_current_constants(db, monkeypatch):
    """버전 필드가 없는 문서를 typed로 읽으면 리터럴 1이 아니라 현재 버전 상수로 채워져야 한다.

    상수를 올렸는데 읽기 경로만 옛 값에 멈춰 있으면(하드코딩된 1) "이 문서가 몇 번째 구조
    버전인가"라는 값 자체가 조용히 틀린 값으로 복원된다 — 상수를 바꾸면 복원값도 따라 바뀌는지
    고정한다.
    """
    monkeypatch.setattr(activity_dto_mapper, "CURRENT_SCHEMA_VERSION", 7)
    monkeypatch.setattr(activity_dto_mapper, "CURRENT_PROCESSING_VERSION", 9)
    repo = ActivityRepository(db)
    db.common_activities.insert_one(
        dict(SAMPLE_ACTIVITY)
    )  # 버전 필드 없이 직접 insert(upsert 우회)

    stored_id = str(db.common_activities.find_one({})["_id"])
    dto = repo.find_by_id_typed(stored_id)

    assert dto.schema_version == 7
    assert dto.processing_version == 9


def test_upsert_stamps_the_current_version_constants(db, monkeypatch):
    """쓰기 경로도 같은 상수를 본다 — 상수를 올리면 이후 upsert되는 문서에 그 값이 찍힌다."""
    monkeypatch.setattr(activity_repository, "CURRENT_SCHEMA_VERSION", 7)
    monkeypatch.setattr(activity_repository, "CURRENT_PROCESSING_VERSION", 9)
    repo = ActivityRepository(db)

    repo.upsert_one(dict(SAMPLE_ACTIVITY))

    stored = db.common_activities.find_one({})
    assert stored["schema_version"] == 7
    assert stored["processing_version"] == 9


@pytest.fixture
def singles(monkeypatch):
    """하나씩 쓴 공고의 원본 ID."""
    written: list[str] = []
    original = ActivityRepository.upsert_one

    def spy(self, activity, *, raw_hash=None):
        written.append(activity["source_native_id"])
        return original(self, activity, raw_hash=raw_hash)

    monkeypatch.setattr(ActivityRepository, "upsert_one", spy)
    return written


def _many(count: int = 3) -> list[dict]:
    return [{**SAMPLE_ACTIVITY, "source_native_id": str(n)} for n in range(count)]


def test_upsert_many_rewrites_only_what_differs(db, singles):
    repo = ActivityRepository(db)
    repo.upsert_many(_many())
    singles.clear()

    changed = _many()
    changed[1]["title"] = "바뀐 제목"
    assert repo.upsert_many(changed) == 3

    assert singles == ["1"]
    assert db["common_activities"].find_one({"source_native_id": "1"})["title"] == "바뀐 제목"


def test_upsert_many_still_records_that_the_activity_was_seen(db, singles):
    repo = ActivityRepository(db)
    repo.upsert_many(_many(1))
    old = datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC)
    db["common_activities"].update_one({}, {"$set": {"last_seen_at": old}})
    singles.clear()

    repo.upsert_many(_many(1))

    assert singles == []
    assert db["common_activities"].find_one({})["last_seen_at"].replace(tzinfo=datetime.UTC) > old


def test_refined_values_do_not_count_as_a_difference(db, singles):
    repo = ActivityRepository(db)
    repo.upsert_many(_many(1))
    db["common_activities"].update_one(
        {},
        {
            "$set": {
                "refined_at": datetime.datetime(2026, 1, 1, tzinfo=datetime.UTC),
                "summary": "정제한 요약",
            }
        },
    )
    singles.clear()

    repo.upsert_many(_many(1))

    assert db["common_activities"].find_one({})["summary"] == (
        "정제한 요약" if "summary" in activity_repository.EXTRACTED_FIELDS else "테스트용 요약"
    )


def test_a_document_missing_server_fields_is_rewritten(db, singles):
    """예전 구조로 저장된 문서는 내용이 같아도 다시 써야 빠진 값이 채워진다."""
    repo = ActivityRepository(db)
    repo.upsert_many(_many(1))
    db["common_activities"].update_one({}, {"$unset": {"opportunity_id": ""}})
    singles.clear()

    repo.upsert_many(_many(1))

    assert singles == ["0"]
    assert db["common_activities"].find_one({})["opportunity_id"] == "linkareer:0"


def test_a_source_that_comes_back_clears_the_unavailable_mark(db, singles):
    repo = ActivityRepository(db)
    repo.upsert_many(_many(1))
    db["common_activities"].update_one({}, {"$set": {"source_check": {"state": "gone"}}})
    singles.clear()

    repo.upsert_many(_many(1))

    assert singles == ["0"]
    assert "source_check" not in db["common_activities"].find_one({})


def test_a_missing_search_event_is_not_skipped(db, singles, monkeypatch):
    """원문만 바뀌었거나 변경 기록이 빠진 공고는 건너뛰면 검색 색인이 영영 따라오지 못한다."""
    settings = activity_repository.get_settings().model_copy(
        update={"ai_index_events_enabled": True}
    )
    monkeypatch.setattr(activity_repository, "get_settings", lambda: settings)
    monkeypatch.setattr(
        ActivityRepository,
        "upsert_one",
        lambda self, activity, *, raw_hash=None: (
            singles.append(activity["source_native_id"]),
            self._upsert_one(activity, raw_hash=raw_hash),
        )[1],
    )
    repo = ActivityRepository(db)
    repo.upsert_many(_many(2))
    singles.clear()
    repo.upsert_many(_many(2))
    assert singles == []

    db["raw_linkareer"].insert_one({"source_native_id": "1", "content_hash": "new"})
    repo.upsert_many(_many(2))
    assert singles == ["1"]
