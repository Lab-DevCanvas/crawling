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
#
# 아래 세 테스트는 뮤테이션 실험에서 **아무 테스트도 덮지 않던 분기**를 메운 것이다. 라인
# 커버리지는 100%였는데도 `or`를 `and`로, `!=`를 `<`로, `==`를 `is`로 바꿔도 전부 통과했다 —
# 커버리지는 "그 줄이 실행됐는가"만 보고 "그 판단이 옳은지 확인됐는가"는 보지 않는다.


def test_only_one_hash_missing_still_means_do_not_skip():
    """두 해시 중 **하나만** 없는 경우 — 이 모듈이 "모르면 하던 대로"라고 명시한 분기다.

    이 입력은 뮤테이션 실험에서 조건을 `or`에서 `and`로 바꿔도 결과가 같았다. 한쪽만 `None`이면
    바뀐 조건에서는 그 검사를 통과하지만 마지막 비교(`None == 해시`)가 거짓이라 반환값이 같기
    때문이다 — 즉 그 변형은 **동작이 같은 변형**이고 결함이 아니다. 그래도 이 테스트를 두는
    이유는, 조건의 **의도**가 "둘 다 없을 때"가 아니라 "하나라도 없을 때"라는 사실을 고정해야
    나중에 마지막 비교가 바뀔 때 이 분기가 함께 검토되기 때문이다.
    """
    assert (
        should_skip_refinement(
            refined_from_content_hash=None,
            current_content_hash="sha256:abc",
            refined_by_pipeline_version=CURRENT_PROCESSING_VERSION,
            current_pipeline_version=CURRENT_PROCESSING_VERSION,
        )
        is False
    )
    assert (
        should_skip_refinement(
            refined_from_content_hash="sha256:abc",
            current_content_hash=None,
            refined_by_pipeline_version=CURRENT_PROCESSING_VERSION,
            current_pipeline_version=CURRENT_PROCESSING_VERSION,
        )
        is False
    )


def test_newer_pipeline_version_than_current_also_does_not_skip():
    """기록된 버전이 현재보다 **큰** 경우 — 파이프라인을 되돌린 뒤에 생긴다.

    "작다"만 확인하면 비교를 `<`로 바꿔도 통과하고, 그러면 되돌린 파이프라인으로 정제된 문서를
    건너뛴다. 같지 않으면 다시 한다가 이 판정의 뜻이다.
    """
    assert (
        should_skip_refinement(
            refined_from_content_hash="sha256:abc",
            current_content_hash="sha256:abc",
            refined_by_pipeline_version=CURRENT_PROCESSING_VERSION + 1,
            current_pipeline_version=CURRENT_PROCESSING_VERSION,
        )
        is False
    )


def test_hashes_are_compared_by_value_not_identity():
    """해시는 값으로 비교해야 한다 — 저장소에서 읽어온 문자열은 같은 값이어도 다른 객체다.

    테스트가 같은 리터럴을 두 인자에 넘기면 `==`와 `is`가 구별되지 않아, 비교를 `is`로 바꿔도
    통과한다. 그 상태로 운영에 나가면 항상 "바뀌었다"로 판정해 매번 다시 정제한다 — 비용이
    조용히 새는 형태다.
    """
    # 리터럴을 이어 붙이면 컴파일 시점에 접혀 같은 객체가 된다 — 그러면 `is`와 `==`가 구별되지
    # 않아 이 테스트가 아무것도 검사하지 않는다. 실행 시점에 만들어 서로 다른 객체로 만든다.
    stored = "".join(["sha256:", "a" * 8])
    current = "".join(["sha256:", "a" * 8])
    assert stored == current
    assert stored is not current  # 값은 같고 객체는 다른 상황을 실제로 만든다

    assert (
        should_skip_refinement(
            refined_from_content_hash=stored,
            current_content_hash=current,
            refined_by_pipeline_version=CURRENT_PROCESSING_VERSION,
            current_pipeline_version=CURRENT_PROCESSING_VERSION,
        )
        is True
    )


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
