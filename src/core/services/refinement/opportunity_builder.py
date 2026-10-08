"""
정제가 끝난 문서 저장소 문서를 **canonical Opportunity로 만든다** — 두 구조를 잇는 유일한 지점.

역할/범위: 순수 변환이다. 저장소도 AI도 부르지 않고, 들어온 값만으로 새 구조를 만든다. 저장은
호출부가 `OpportunityRepositoryPort`로 한다.

## 왜 이 파일이 필요한가

개편 전 구조는 "수집 결과에 정제 결과를 덧칠한 문서"이고, 새 구조는 "정제가 끝난 기회"다. 담는
사실은 같지만 모양이 다르다 — 분류가 유형과 분야로 갈리고, 기관이 배열이 되고, 근거 문장이
필드별 목록으로 모인다. 그 옮기기를 한 곳에 모아 두면 정제 파이프라인은 자기 일(값 채우기)만
하고, 파이프라인을 고칠 때 저장 구조를 함께 건드리지 않게 된다.

## 옮길 수 없는 것

개편 전 구조에 없는 값은 만들어내지 않는다 — 없으면 `None`이나 빈 목록이다. 지원 대상, 활동
방식, 문의처, 채용 상세, 제출 서류, 조회수는 개편 전 정제 파이프라인이 채운 적이 없으므로 비어
있다. 그 값들은 정제 단계가 새로 뽑기 시작할 때 채워진다.

**분야(`categories`)도 비어 있다.** 개편 전 분류값은 유형 쪽으로 대응되고(유형과 분야는 다른
축이다), 분야를 뽑는 단계는 아직 없다. 없는 값을 유형에서 추측해 채우면 틀린 분야가 사실처럼
남는다.
"""

from __future__ import annotations

import uuid

from src.core.types.opportunity.enums import (
    LEGACY_CATEGORY_TO_TYPE,
    ApplyMethod,
    OpportunityType,
    OrganizationRole,
    PeriodType,
    PublishStatus,
    RegionType,
)
from src.core.types.opportunity.models import (
    Application,
    Benefits,
    Eligibility,
    EligibilityCondition,
    EligibilityRuleGroup,
    EligibilityRuleSet,
    FieldEvidence,
    Opportunity,
    OpportunitySource,
    OrganizationRef,
    Period,
    Quality,
    RegionRef,
)
from src.core.types.persistence.common_activity import CommonActivity
from src.core.types.persistence.schema_versions import CURRENT_PROCESSING_VERSION

# 개편 전 기간 상태 → 새 기간 종류.
#
# 개편 전에는 하나의 값이 "기간의 종류"와 "지금 모집 중인가"를 겸했다. 새 구조는 종류만 저장하고
# 상태는 날짜에서 계산하므로, 날짜로 판정되는 값(진행중·마감·예정)은 전부 "고정 기간"으로 옮긴다 —
# 그 세 값이 뜻하던 상태는 날짜가 이미 담고 있다.
_PERIOD_TYPE_BY_LEGACY_STATUS: dict[str, PeriodType] = {
    "ongoing": PeriodType.FIXED,
    "upcoming": PeriodType.FIXED,
    "expired": PeriodType.FIXED,
    "always_open": PeriodType.ALWAYS_OPEN,
    "unknown": PeriodType.UNSPECIFIED,
}

# 기관 역할은 개편 전 구조에 없다. 정제 단계가 뽑은 것은 "주관기관" 하나뿐이므로 그 역할로 옮긴다 —
# 역할을 모르는 채 비워 두면 배열의 뜻이 사라지고, 다른 역할로 추측하면 틀린 사실이 남는다.
_LEGACY_ORGANIZATION_ROLE = OrganizationRole.ORGANIZER


def _period(activity: CommonActivity) -> Period:
    return Period(
        period_type=_PERIOD_TYPE_BY_LEGACY_STATUS.get(
            activity.period_status, PeriodType.UNSPECIFIED
        ),
        application_start_date=_as_date(activity.period_start),
        application_end_date=_as_date(activity.period_end),
        raw_period_text=activity.raw_period_text,
    )


def _as_date(value: str | None):
    """개편 전 구조는 날짜를 ISO 문자열로 들고 있다. 형식이 아닌 값은 버리고 원문에 맡긴다."""
    if not value:
        return None
    from datetime import date

    try:
        return date.fromisoformat(value)
    except ValueError:
        # 파싱할 수 없는 표기는 `raw_period_text`가 그대로 들고 있다 — 추측해 채우지 않는다.
        return None


def _evidence(activity: CommonActivity) -> list[FieldEvidence]:
    """개편 전 구조는 근거 문장을 값 옆에 하나씩 달고 있다. 새 구조는 필드 경로별 목록이다."""
    items: list[FieldEvidence] = []
    if activity.organization is not None and activity.organization.evidence:
        items.append(
            FieldEvidence(field_path="organizations", quote=activity.organization.evidence)
        )
    if activity.application is not None and activity.application.evidence:
        items.append(FieldEvidence(field_path="application", quote=activity.application.evidence))
    for index, benefit in enumerate(activity.benefits):
        if benefit.evidence:
            items.append(
                FieldEvidence(field_path=f"benefits.benefit_types[{index}]", quote=benefit.evidence)
            )
    rule = activity.eligibility_rule
    if rule is not None:
        for group in rule.groups:
            for condition in group.conditions:
                if condition.evidence:
                    items.append(
                        FieldEvidence(
                            field_path=f"eligibility.{condition.field}", quote=condition.evidence
                        )
                    )
    return items


def _eligibility_rules(activity: CommonActivity) -> EligibilityRuleSet | None:
    rule = activity.eligibility_rule
    if rule is None:
        return None
    return EligibilityRuleSet(
        groups=[
            EligibilityRuleGroup(
                conditions=[
                    EligibilityCondition(
                        field_name=condition.field,
                        operator=condition.operator,
                        value=list(condition.value),
                        negate=condition.negate,
                        evidence=condition.evidence,
                    )
                    for condition in group.conditions
                ]
            )
            for group in rule.groups
        ],
        manual_checks=list(rule.manual_checks),
    )


def _sources(activity: CommonActivity, content_hash: str | None) -> list[OpportunitySource]:
    """대표 출처 하나와, 중복 판정이 붙여 둔 다른 출처들.

    원문 해시는 대표 출처에만 붙인다 — 개편 전 구조는 그 값을 문서 하나에 들고 있어 어느 출처의
    원문을 정제했는지 구분하지 않았다. 새 구조는 출처마다 들고 있으므로, 아는 만큼만 옮기고
    나머지는 비워 둔다(그 출처는 다음 정제에서 다시 판정된다).
    """
    primary = OpportunitySource(
        source=activity.source,
        source_native_id=activity.source_native_id,
        source_url=activity.detail_url,
        first_collected_at=activity.first_collected_at,
        last_seen_at=activity.last_seen_at,
        deduplication_confidence=activity.merge_confidence,
        refined_from_content_hash=content_hash,
    )
    others = [
        OpportunitySource(
            source=reference.source,
            source_native_id=reference.source_native_id,
            source_url=reference.detail_url,
            deduplication_confidence=activity.merge_confidence,
        )
        for reference in activity.also_available_on
    ]
    return [primary, *others]


def build_opportunity(
    activity: CommonActivity,
    *,
    content_hash: str | None = None,
    opportunity_id: str | None = None,
) -> Opportunity:
    """정제된 문서 하나를 canonical Opportunity로 옮긴다.

    `opportunity_id`를 넘기면 그 값을 쓴다(이미 저장된 기회를 갱신하는 경우). 안 넘기면 새로
    발급한다 — 저장 계층이 출처 쌍으로 기존 기회를 찾으면 그쪽 식별자를 지키므로, 여기서 발급한
    값이 버려지는 것은 정상이다.

    개편 전 구조에 없는 값은 만들어내지 않는다(모듈 docstring 참고).
    """
    return Opportunity(
        opportunity_id=opportunity_id or str(uuid.uuid4()),
        type=LEGACY_CATEGORY_TO_TYPE.get(activity.category, OpportunityType.OTHER),
        title=activity.title or "",
        period=_period(activity),
        sources=_sources(activity, content_hash),
        summary=activity.summary,
        organizations=(
            [
                OrganizationRef(
                    name=activity.organization.name,
                    role=_LEGACY_ORGANIZATION_ROLE,
                )
            ]
            if activity.organization is not None and activity.organization.name
            else []
        ),
        regions=[RegionRef(type=RegionType.ELIGIBILITY, sido=code) for code in activity.regions],
        eligibility=Eligibility(),
        eligibility_rules=_eligibility_rules(activity),
        benefits=Benefits(
            # 개편 전 혜택 항목은 자유 문자열이라 새 어휘로 옮길 수 없다. 원문은 버리지 않고
            # 문구로 모아 둔다 — 어휘로 분류하는 일은 정제 단계가 새로 해야 한다.
            benefit_text="\n".join(
                f"{item.type}: {item.amount}"
                for item in activity.benefits
                if item.type or item.amount
            )
            or None,
            top_prize_amount=max(
                (item.amount_krw for item in activity.benefits if item.amount_krw is not None),
                default=None,
            ),
        ),
        application=(
            Application(
                apply_method=ApplyMethod.UNKNOWN,
                apply_url=activity.application.url,
                official_url=activity.detail_url,
            )
            if activity.application is not None
            else Application(apply_method=ApplyMethod.UNKNOWN, official_url=activity.detail_url)
        ),
        quality=Quality(
            publish_status=PublishStatus(activity.publish_status),
            quality_issues=list(activity.quality_issues),
            extraction_confidence=activity.refinement_confidence,
        ),
        evidence=_evidence(activity),
        created_at=activity.first_collected_at,
        updated_at=activity.refined_at,
        refined_by_pipeline_version=CURRENT_PROCESSING_VERSION,
    )
