"""
원본 아이템에서 규칙만으로 확정되는 공통 필드(기관·지역·혜택·분류·지원 정보·자격조건)를 만든다.

역할/범위: 소스별로 원본 필드를 읽는 일은 `canonical_mapping.py`가 하고, 이 파일은 그 결과를
`common_activities`의 필드 모양으로 바꾸기만 한다. 소스별 규칙을 두 곳에 두지 않기 위해서다.
어느 소스가 무엇을 채우는지는 `canonical_coverage.py`의 표가, 실제로 얼마나 채워지는지는
`field_contract.py`의 최소 비율이 확인한다.

원칙: 원본에 있는 값만 옮긴다. 확인되지 않는 값은 비워 둔다 — 정제 단계(AI)가 나중에 채울 수
있고, 정제가 만든 값은 재수집이 덮어쓰지 않는다(`ActivityRepository`).
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime

from src.collectors.period import today_kst
from src.core.services.collection.canonical_mapping import MappingContext, to_opportunity
from src.core.types.opportunity.enums import ExperienceType
from src.core.types.opportunity.models import Opportunity
from src.core.types.persistence.common_activity import (
    ApplicationInfo,
    BenefitItem,
    EligibilityCondition,
    EligibilityRule,
    EligibilityRuleGroup,
    OrganizationInfo,
)

#: 정제 단계의 구조화 추출도 쓰는 필드. 정제된 문서에서는 재수집이 덮어쓰지 않는다.
EXTRACTED_FIELDS = ("organization", "application", "benefits", "regions", "tags")
#: 정제 단계의 자격 구조화도 쓰는 필드. 위와 같은 이유로 따로 묶는다.
ELIGIBILITY_FIELDS = ("eligibility_rule", "eligibility_confidence")

#: 혜택 원문의 종류. 원문을 읽지 않고 공고 유형만으로 정할 수 있는 이름이다.
_BENEFIT_TYPES = {"contest": "시상내역", "activity": "활동혜택"}
_DEFAULT_BENEFIT_TYPE = "지원내용"
#: 채용 공고의 경력 조건 명칭. 무관은 조건이 아니라서 뺀다.
_EXPERIENCE = {
    ExperienceType.ENTRY: "신입",
    ExperienceType.EXPERIENCED: "경력",
    ExperienceType.ENTRY_OR_EXPERIENCED: "신입·경력",
}


def structured_fields(source: str, item: dict, category: str) -> dict:
    """원본 하나의 구조화 필드. 변환할 수 없는 원본이면 빈 딕셔너리다."""
    opportunity = to_opportunity(
        source, item, context=MappingContext(seen_at=datetime.now(UTC), today=today_kst())
    )
    if opportunity is None:
        return {}
    rule = _eligibility_rule(opportunity)
    organization = _organization(opportunity)
    application = _application(opportunity)
    return {
        "organization": asdict(organization) if organization else None,
        "application": asdict(application) if application else None,
        "benefits": [asdict(benefit) for benefit in _benefits(opportunity, category)],
        "regions": list(dict.fromkeys(ref.sido for ref in opportunity.regions if ref.sido)),
        "tags": list(opportunity.raw_categories),
        "eligibility_rule": asdict(rule) if rule else None,
        # 원본의 구조화된 값을 그대로 옮긴 규칙이라 추출 오차가 없다.
        "eligibility_confidence": 1.0 if rule else None,
    }


def _organization(opportunity: Opportunity) -> OrganizationInfo | None:
    """첫 번째 기관. 소스별 변환이 주관기관을 맨 앞에 둔다."""
    if not opportunity.organizations:
        return None
    name = opportunity.organizations[0].name
    return OrganizationInfo(name=name, evidence=name)


def _application(opportunity: Opportunity) -> ApplicationInfo | None:
    period, application = opportunity.period, opportunity.application
    start, end = period.application_start_date, period.application_end_date
    url = application.apply_url or application.official_url
    if start is None and end is None and url is None:
        return None
    return ApplicationInfo(
        start_date=start.isoformat() if start else None,
        deadline=end.isoformat() if end else None,
        url=url,
        evidence=period.raw_period_text,
    )


def _benefits(opportunity: Opportunity, category: str) -> list[BenefitItem]:
    """금액 필드를 따로 주는 소스만 숫자를 채운다. 서술형 혜택은 원문을 그대로 담고 금액을 추정하지
    않는다 — 한 문장에 최고액·총액·월별 금액이 섞여 있다."""
    benefits = opportunity.benefits
    items = [
        BenefitItem(type=label, amount=f"{amount:,}원", evidence=str(amount), amount_krw=amount)
        for label, amount in (
            ("최고 상금", benefits.top_prize_amount),
            ("총 상금", benefits.total_prize_amount),
        )
        if amount
    ]
    if benefits.benefit_text:
        items.append(
            BenefitItem(
                type=_BENEFIT_TYPES.get(category, _DEFAULT_BENEFIT_TYPE),
                amount=benefits.benefit_text,
                evidence=benefits.benefit_text,
            )
        )
    return items


def _eligibility_rule(opportunity: Opportunity) -> EligibilityRule | None:
    """규칙이 있으면 옮기고, 자격 서술만 있으면 사람이 확인할 조건으로 담는다."""
    rules = opportunity.eligibility_rules
    if rules is not None:
        return EligibilityRule(
            groups=[
                EligibilityRuleGroup(
                    conditions=[
                        EligibilityCondition(
                            field=condition.field_name,
                            operator=condition.operator,
                            value=list(condition.value),
                            negate=condition.negate,
                            evidence=condition.evidence,
                        )
                        for condition in group.conditions
                    ]
                )
                for group in rules.groups
            ],
            manual_checks=list(rules.manual_checks),
        )
    eligibility = opportunity.eligibility
    conditions = list(eligibility.additional_conditions)
    experience = (
        _EXPERIENCE.get(eligibility.experience_type) if eligibility.experience_type else None
    )
    if experience:
        years = eligibility.min_experience_years
        conditions.append(f"경력 조건: {experience}" + (f" {years}년 이상" if years else ""))
    return EligibilityRule(groups=[], manual_checks=conditions) if conditions else None
