"""
버전/변경 관리(src/core/services/refinement/versioning.py) 테스트 — 해피/엣지 케이스.
"""

from src.core.services.refinement.versioning import build_signature, should_skip_refinement
from src.core.types.persistence.common_activity import (
    ApplicationInfo,
    BenefitItem,
    EligibilityCondition,
    EligibilityRule,
    EligibilityRuleGroup,
    OrganizationInfo,
)
from src.core.types.persistence.schema_versions import CURRENT_PROCESSING_VERSION

# ── should_skip_refinement ───────────────────────────────────────────────


def test_same_hash_and_same_pipeline_version_means_skip():
    assert (
        should_skip_refinement(
            refined_from_content_hash="sha256:abc",
            current_content_hash="sha256:abc",
            refined_by_pipeline_version=CURRENT_PROCESSING_VERSION,
            current_pipeline_version=CURRENT_PROCESSING_VERSION,
        )
        is True
    )


def test_same_hash_but_older_pipeline_version_does_not_skip():
    """정제 로직이 바뀌면(파이프라인 버전이 오르면) 원문이 그대로여도 다시 정제해야 한다 —
    이 한 줄이 "새 정제 필드가 기존 문서에 영원히 안 채워진다"를 막는다."""
    assert (
        should_skip_refinement(
            refined_from_content_hash="sha256:abc",
            current_content_hash="sha256:abc",
            refined_by_pipeline_version=CURRENT_PROCESSING_VERSION - 1,
            current_pipeline_version=CURRENT_PROCESSING_VERSION,
        )
        is False
    )


def test_unknown_pipeline_version_does_not_skip():
    """이 필드가 생기기 전에 정제된 문서는 어느 파이프라인으로 정제됐는지 알 수 없다 —
    "모르면 하던 대로"가 아니라 "모르면 다시 한다"가 안전한 쪽이다(빠뜨리는 것보다 낫다)."""
    assert (
        should_skip_refinement(
            refined_from_content_hash="sha256:abc",
            current_content_hash="sha256:abc",
            refined_by_pipeline_version=None,
            current_pipeline_version=CURRENT_PROCESSING_VERSION,
        )
        is False
    )


def test_different_hash_means_do_not_skip():
    assert (
        should_skip_refinement(
            refined_from_content_hash="sha256:abc",
            current_content_hash="sha256:xyz",
            refined_by_pipeline_version=CURRENT_PROCESSING_VERSION,
            current_pipeline_version=CURRENT_PROCESSING_VERSION,
        )
        is False
    )


def test_no_previous_hash_means_do_not_skip():
    """최초 정제(아직 refined_from_content_hash가 없음)는 항상 시도해야 한다."""
    assert (
        should_skip_refinement(
            refined_from_content_hash=None,
            current_content_hash="sha256:abc",
            refined_by_pipeline_version=CURRENT_PROCESSING_VERSION,
            current_pipeline_version=CURRENT_PROCESSING_VERSION,
        )
        is False
    )


def test_raw_without_content_hash_means_do_not_skip():
    """raw 문서에 content_hash 자체가 없는 극단적 경우(방어적 기본값)도 항상 시도한다 —
    "모르면 하던 대로"가 안전하다."""
    assert (
        should_skip_refinement(
            refined_from_content_hash="sha256:abc",
            current_content_hash=None,
            refined_by_pipeline_version=CURRENT_PROCESSING_VERSION,
            current_pipeline_version=CURRENT_PROCESSING_VERSION,
        )
        is False
    )


# ── build_signature ───────────────────────────────────────────────────────

_BASE_KWARGS = dict(
    organization=None,
    application=None,
    benefits=[],
    regions=[],
    tags=[],
    status=None,
    category="contest",
    eligibility_rule=None,
)


def test_identical_inputs_produce_identical_signature():
    assert build_signature(**_BASE_KWARGS) == build_signature(**_BASE_KWARGS)


def test_evidence_only_difference_does_not_change_signature():
    """evidence 문구만 다르면(값 자체는 같으면) 서명이 같아야 한다 — "의미 있는 변경"이 아니다."""
    kwargs_a = {**_BASE_KWARGS, "organization": OrganizationInfo(name="A재단", evidence="원문 A")}
    kwargs_b = {
        **_BASE_KWARGS,
        "organization": OrganizationInfo(name="A재단", evidence="다른 원문 인용"),
    }
    assert build_signature(**kwargs_a) == build_signature(**kwargs_b)


def test_organization_name_change_changes_signature():
    kwargs_a = {**_BASE_KWARGS, "organization": OrganizationInfo(name="A재단", evidence="e")}
    kwargs_b = {**_BASE_KWARGS, "organization": OrganizationInfo(name="B재단", evidence="e")}
    assert build_signature(**kwargs_a) != build_signature(**kwargs_b)


def test_application_url_change_changes_signature():
    kwargs_a = {
        **_BASE_KWARGS,
        "application": ApplicationInfo(
            start_date=None, deadline=None, url="https://a", evidence="e"
        ),
    }
    kwargs_b = {
        **_BASE_KWARGS,
        "application": ApplicationInfo(
            start_date=None, deadline=None, url="https://b", evidence="e"
        ),
    }
    assert build_signature(**kwargs_a) != build_signature(**kwargs_b)


def test_benefit_amount_krw_change_changes_signature_but_amount_krw_none_vs_same_text_does_not():
    kwargs_a = {
        **_BASE_KWARGS,
        "benefits": [
            BenefitItem(type="상금", amount="100만원", evidence="e", amount_krw=1_000_000)
        ],
    }
    kwargs_b = {
        **_BASE_KWARGS,
        "benefits": [
            BenefitItem(type="상금", amount="100만원", evidence="e", amount_krw=1_000_000)
        ],
    }
    kwargs_c = {
        **_BASE_KWARGS,
        "benefits": [
            BenefitItem(type="상금", amount="200만원", evidence="e", amount_krw=2_000_000)
        ],
    }
    assert build_signature(**kwargs_a) == build_signature(**kwargs_b)
    assert build_signature(**kwargs_a) != build_signature(**kwargs_c)


def test_regions_and_tags_order_does_not_affect_signature():
    """회귀 방지 — Claude가 같은 지역/태그를 다른 순서로 반환해도
    "의미 있는 변경"이 아니므로 서명이 같아야 한다(재현: 같은 raw를 두 번 호출해 LLM이 순서만
    다르게 응답하는 상황을 흉내)."""
    kwargs_a = {**_BASE_KWARGS, "regions": ["SEOUL", "GYEONGGI"], "tags": ["청년", "지원"]}
    kwargs_b = {**_BASE_KWARGS, "regions": ["GYEONGGI", "SEOUL"], "tags": ["지원", "청년"]}
    assert build_signature(**kwargs_a) == build_signature(**kwargs_b)


def test_regions_content_change_still_changes_signature():
    kwargs_a = {**_BASE_KWARGS, "regions": ["SEOUL", "GYEONGGI"]}
    kwargs_b = {**_BASE_KWARGS, "regions": ["SEOUL", "BUSAN"]}
    assert build_signature(**kwargs_a) != build_signature(**kwargs_b)


def test_category_change_changes_signature():
    kwargs_a = {**_BASE_KWARGS, "category": "contest"}
    kwargs_b = {**_BASE_KWARGS, "category": "youth-policy"}
    assert build_signature(**kwargs_a) != build_signature(**kwargs_b)


def test_eligibility_rule_condition_change_changes_signature():
    rule_a = EligibilityRule(
        groups=[
            EligibilityRuleGroup(
                conditions=[
                    EligibilityCondition(
                        field="age", operator="BETWEEN", value=[19, 39], negate=False, evidence="e"
                    )
                ]
            )
        ],
        manual_checks=[],
    )
    rule_b = EligibilityRule(
        groups=[
            EligibilityRuleGroup(
                conditions=[
                    EligibilityCondition(
                        field="age", operator="BETWEEN", value=[19, 34], negate=False, evidence="e"
                    )
                ]
            )
        ],
        manual_checks=[],
    )
    assert build_signature(**{**_BASE_KWARGS, "eligibility_rule": rule_a}) != build_signature(
        **{**_BASE_KWARGS, "eligibility_rule": rule_b}
    )


def test_eligibility_rule_evidence_only_difference_does_not_change_signature():
    rule_a = EligibilityRule(
        groups=[
            EligibilityRuleGroup(
                conditions=[
                    EligibilityCondition(
                        field="age",
                        operator="BETWEEN",
                        value=[19, 39],
                        negate=False,
                        evidence="원문1",
                    )
                ]
            )
        ],
        manual_checks=[],
    )
    rule_b = EligibilityRule(
        groups=[
            EligibilityRuleGroup(
                conditions=[
                    EligibilityCondition(
                        field="age",
                        operator="BETWEEN",
                        value=[19, 39],
                        negate=False,
                        evidence="원문2",
                    )
                ]
            )
        ],
        manual_checks=[],
    )
    assert build_signature(**{**_BASE_KWARGS, "eligibility_rule": rule_a}) == build_signature(
        **{**_BASE_KWARGS, "eligibility_rule": rule_b}
    )


def test_benefits_order_does_not_affect_signature():
    a = BenefitItem(type="상금", amount="100만원", evidence="e", amount_krw=1_000_000)
    b = BenefitItem(type="수료증", amount=None, evidence="e", amount_krw=None)
    kwargs_a = {**_BASE_KWARGS, "benefits": [a, b]}
    kwargs_b = {**_BASE_KWARGS, "benefits": [b, a]}
    assert build_signature(**kwargs_a) == build_signature(**kwargs_b)


def test_eligibility_group_and_condition_order_does_not_affect_signature():
    """그룹 간은 AND, 그룹 내부는 OR — 둘 다 순서 불변 연산이므로 응답 순서가 달라도 같은
    규칙이면 서명도 같아야 한다."""
    age_condition = EligibilityCondition(
        field="age", operator="BETWEEN", value=[19, 39], negate=False, evidence="e"
    )
    region_condition = EligibilityCondition(
        field="region", operator="IN", value=["SEOUL"], negate=False, evidence="e"
    )
    rule_a = EligibilityRule(
        groups=[
            EligibilityRuleGroup(conditions=[age_condition]),
            EligibilityRuleGroup(conditions=[region_condition]),
        ],
        manual_checks=["A", "B"],
    )
    rule_b = EligibilityRule(
        groups=[
            EligibilityRuleGroup(conditions=[region_condition]),
            EligibilityRuleGroup(conditions=[age_condition]),
        ],
        manual_checks=["B", "A"],
    )
    assert build_signature(**{**_BASE_KWARGS, "eligibility_rule": rule_a}) == build_signature(
        **{**_BASE_KWARGS, "eligibility_rule": rule_b}
    )


def test_none_eligibility_rule_differs_from_manual_checks_only_rule():
    rule_manual_only = EligibilityRule(groups=[], manual_checks=["심사위원 재량"])
    assert build_signature(**_BASE_KWARGS) != build_signature(
        **{**_BASE_KWARGS, "eligibility_rule": rule_manual_only}
    )
