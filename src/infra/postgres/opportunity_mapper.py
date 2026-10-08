"""
도메인 `Opportunity` ↔ 관계형 테이블 행 변환.

역할/범위: 구조 대응을 **실제로 수행하는** 유일한 지점이다.
`tests/unit/test_opportunity_storage_contract.py`가 "모든 도메인 필드에 저장할 자리가 있는가"를
지키고, 이 파일이 그 자리에 실제로 넣고 꺼낸다. 둘이 갈리면 계약은 통과하는데 값이 사라지므로,
왕복(도메인 → 행 → 도메인) 테스트가 이 파일의 정합성을 고정한다.

## 왜 별도 파일인가

테이블 정의(`opportunity_tables.py`)는 "무엇을 어떻게 저장하는가"를, 이 파일은 "도메인 값을 그
자리에 어떻게 옮기는가"를 갖는다. 한 파일에 두면 테이블을 읽으려는 사람이 변환 코드를 함께
읽어야 하고, 변환을 고치려는 사람이 테이블 정의를 건드릴 위험이 생긴다.

## 자식 테이블을 지우고 다시 넣는 이유

정제 결과는 "이 기회의 현재 모습"이라 부분 갱신이 아니다. 분야가 셋에서 둘로 줄었을 때 무엇을
지워야 하는지 계산하는 것보다, 그 기회의 자식 행을 모두 지우고 새로 넣는 것이 단순하고 틀릴
여지가 적다. 기회 하나에 달리는 자식 행이 수십 개 수준이라 비용도 문제가 되지 않는다.
"""

from __future__ import annotations

import dataclasses
from typing import Any

from src.core.types.opportunity.enums import (
    ActivityMode,
    AgeRestrictionType,
    ApplyMethod,
    BenefitType,
    Category,
    EducationLevel,
    EmploymentStatus,
    EmploymentType,
    ExperienceType,
    OpportunityType,
    OrganizationRole,
    PeriodType,
    PublishStatus,
    RegionType,
    SummarySource,
    TargetGroup,
)
from src.core.types.opportunity.models import (
    Application,
    Benefits,
    Contact,
    DocumentRef,
    Eligibility,
    EligibilityCondition,
    EligibilityRuleGroup,
    EligibilityRuleSet,
    FieldEvidence,
    IncomeCondition,
    JobDetails,
    Opportunity,
    OpportunitySource,
    OrganizationRef,
    Period,
    Quality,
    RegionRef,
)
from src.infra.postgres.opportunity_tables import (
    OpportunityBenefitsRow,
    OpportunityBenefitTypeRow,
    OpportunityCategoryRow,
    OpportunityDocumentRow,
    OpportunityEducationLevelRow,
    OpportunityEligibilityRow,
    OpportunityEmploymentStatusRow,
    OpportunityEmploymentTypeRow,
    OpportunityEvidenceRow,
    OpportunityJobDetailsRow,
    OpportunityOrganizationRow,
    OpportunityRegionRow,
    OpportunityRow,
    OpportunitySourceRow,
    OpportunityTargetGroupRow,
)

# 기회에 달리는 자식 관계의 이름 — 갱신할 때 "먼저 비우고 다시 넣는" 순서를 리포지터리가
# 밟으려면 그 목록이 필요하다. 목록을 두 곳에 적지 않도록 여기서 내보낸다.
CHILD_COLLECTIONS: tuple[str, ...] = (
    "sources",
    "organizations",
    "categories",
    "target_groups",
    "regions",
    "documents",
    "evidence",
)
CHILD_SINGLETONS: tuple[str, ...] = ("eligibility", "benefits", "job_details")


def _rules_to_json(rules: EligibilityRuleSet | None) -> dict[str, Any] | None:
    """판정 규칙 트리를 JSON으로. 재귀 구조라 관계로 펴지 않는다(테이블 정의 docstring 참고)."""
    return dataclasses.asdict(rules) if rules is not None else None


def _rules_from_json(payload: dict[str, Any] | None) -> EligibilityRuleSet | None:
    """JSON에서 규칙 트리를 복원한다.

    `dataclasses.asdict()`가 중첩 dataclass를 dict로 펴 놓으므로 되돌릴 때도 단계별로 감싼다 —
    dict를 그대로 넘기면 타입은 통과하지만 dataclass가 아니라 조용히 dict인 객체가 된다.
    """
    if payload is None:
        return None
    groups = [
        EligibilityRuleGroup(
            conditions=[EligibilityCondition(**condition) for condition in group["conditions"]]
        )
        for group in payload.get("groups", [])
    ]
    return EligibilityRuleSet(groups=groups, manual_checks=list(payload.get("manual_checks", [])))


def to_row(opportunity: Opportunity) -> OpportunityRow:
    """도메인 기회를 **새 행 묶음**으로 옮긴다(자식 행까지 붙인 상태로 돌려준다).

    이미 저장된 행을 갱신할 때는 이것을 쓰지 않는다 — `apply_to_row()`를 쓴다. 두 객체를 만들어
    값을 옮기면, 자식 행의 부모 참조를 통해 **쓰지 않으려던 객체까지 세션에 끌려 들어가** 같은
    기본키로 다시 INSERT된다(실제 데이터베이스에서 기본키 중복으로 드러났다).
    """
    row = OpportunityRow()
    apply_to_row(opportunity, row)
    # 식별자와 시각은 `apply_to_row()`가 건드리지 않는다(이미 저장된 행의 것을 지켜야 하므로).
    # 새 행을 만드는 이 함수는 그 셋까지 채워 완전한 행을 돌려준다 — 비어 있는 식별자를 대신
    # 발급하는 것은 리포지터리의 몫이다(저장 시점에만 필요한 판단이라서다).
    row.id = opportunity.opportunity_id
    row.created_at = opportunity.created_at
    row.updated_at = opportunity.updated_at
    return row


def apply_to_row(opportunity: Opportunity, row: OpportunityRow) -> None:
    """도메인 기회의 값을 **주어진 행에** 적용한다(새 행이든 이미 저장된 행이든).

    자식 목록은 갈아끼운다 — `delete-orphan` 덕에 옛 행은 함께 지워진다. 식별자와 최초 생성
    시각은 **건드리지 않는다**: 재수집이 그 둘을 바꾸면 그 기회를 가리키던 참조가 끊기고 "언제
    처음 봤는가"가 매번 지금으로 덮어써진다. 그 둘의 관리는 호출부(리포지터리)가 한다.
    """
    period = opportunity.period
    benefits = opportunity.benefits
    contact = opportunity.contact
    quality = opportunity.quality

    # 스칼라 칼럼을 한 자리에서 옮긴다. 이름을 짝지어 두면 칼럼을 더할 때 한 줄만 늘어나고,
    # 생성자 호출이 아니라 대입이라 이미 저장된 행에도 그대로 쓸 수 있다.
    scalars = {
        "type": opportunity.type,
        "title": opportunity.title,
        "summary": opportunity.summary,
        "summary_source": opportunity.summary_source,
        "description": opportunity.description,
        "period_type": period.period_type,
        "application_start_date": period.application_start_date,
        "application_end_date": period.application_end_date,
        "activity_start_date": period.activity_start_date,
        "activity_end_date": period.activity_end_date,
        "raw_period_text": period.raw_period_text,
        "activity_mode": opportunity.activity_mode,
        "apply_method": opportunity.application.apply_method,
        "apply_url": opportunity.application.apply_url,
        "official_url": opportunity.application.official_url,
        "contact_department": contact.department,
        "contact_person_name": contact.person_name,
        "contact_phone": contact.phone,
        "contact_email": contact.email,
        "publish_status": quality.publish_status,
        "extraction_confidence": quality.extraction_confidence,
        "quality_issues": list(quality.quality_issues),
        "raw_categories": list(opportunity.raw_categories),
        "view_count": opportunity.view_count,
        # 생성·수정 시각은 여기서 옮기지 않는다 — 갱신 때 최초 생성 시각이 덮어써진다.
        # 새 행은 `to_row()`가, 갱신은 리포지터리가 각자 정한다.
        "refined_by_pipeline_version": opportunity.refined_by_pipeline_version,
        "schema_version": opportunity.schema_version,
        "processing_version": opportunity.processing_version,
    }
    for column, value in scalars.items():
        setattr(row, column, value)

    row.sources = [
        OpportunitySourceRow(
            source=source.source,
            source_native_id=source.source_native_id,
            source_url=source.source_url,
            raw_ref=source.raw_ref,
            first_collected_at=source.first_collected_at,
            last_seen_at=source.last_seen_at,
            deduplication_confidence=source.deduplication_confidence,
            refined_from_content_hash=source.refined_from_content_hash,
        )
        for source in opportunity.sources
    ]
    row.organizations = [
        OpportunityOrganizationRow(name=org.name, role=org.role)
        for org in opportunity.organizations
    ]
    row.categories = [
        OpportunityCategoryRow(category=category) for category in opportunity.categories
    ]
    row.target_groups = [
        OpportunityTargetGroupRow(target_group=group) for group in opportunity.target_groups
    ]
    row.regions = [
        OpportunityRegionRow(
            type=region.type,
            country=region.country,
            sido=region.sido,
            sigungu=region.sigungu,
        )
        for region in opportunity.regions
    ]
    row.documents = [
        OpportunityDocumentRow(name=document.name, url=document.url)
        for document in opportunity.application.documents
    ]
    row.evidence = [
        OpportunityEvidenceRow(field_path=item.field_path, quote=item.quote)
        for item in opportunity.evidence
    ]

    eligibility = opportunity.eligibility
    income = eligibility.income_condition
    eligibility_row = OpportunityEligibilityRow(
        age_restriction_type=eligibility.age_restriction_type,
        min_age=eligibility.min_age,
        max_age=eligibility.max_age,
        experience_type=eligibility.experience_type,
        min_experience_years=eligibility.min_experience_years,
        income_median_ratio_max=income.median_income_ratio_max if income else None,
        income_description=income.description if income else None,
        additional_conditions=list(eligibility.additional_conditions),
        rules=_rules_to_json(opportunity.eligibility_rules),
    )
    eligibility_row.education_levels = [
        OpportunityEducationLevelRow(education_level=level)
        for level in eligibility.education_levels
    ]
    eligibility_row.employment_statuses = [
        OpportunityEmploymentStatusRow(employment_status=status)
        for status in eligibility.employment_statuses
    ]
    row.eligibility = eligibility_row

    benefits_row = OpportunityBenefitsRow(
        benefit_text=benefits.benefit_text,
        top_prize_amount=benefits.top_prize_amount,
        total_prize_amount=benefits.total_prize_amount,
        currency=benefits.currency,
    )
    benefits_row.benefit_types = [
        OpportunityBenefitTypeRow(benefit_type=benefit_type)
        for benefit_type in benefits.benefit_types
    ]
    row.benefits = benefits_row

    if opportunity.job_details is not None:
        job = opportunity.job_details
        job_row = OpportunityJobDetailsRow(
            job_roles=list(job.job_roles),
            salary_min=job.salary_min,
            salary_max=job.salary_max,
            salary_type=job.salary_type,
        )
        job_row.employment_types = [
            OpportunityEmploymentTypeRow(employment_type=employment_type)
            for employment_type in job.employment_types
        ]
        row.job_details = job_row
    else:
        # 채용이 아닌 기회로 바뀌었으면 옛 채용 상세를 지운다 — 남겨 두면 "해당 없음"과
        # "정보 없음"이 구분되지 않는다. `delete-orphan`이 실제 행을 지운다.
        row.job_details = None


def to_domain(row: OpportunityRow) -> Opportunity:
    """행 묶음을 도메인 기회로 되돌린다.

    자식 테이블이 비어 있는 것과 아예 없는 것을 구분한다 — 자격조건 행이 없으면 기본값
    `Eligibility()`를 쓰고, 있는데 학력 목록이 비었으면 빈 목록이다. 둘을 섞으면 "자격조건을
    아직 추출하지 않았다"와 "학력 제한이 없다"가 같아 보인다.
    """
    eligibility_row = row.eligibility
    if eligibility_row is None:
        eligibility = Eligibility()
    else:
        income = None
        if (
            eligibility_row.income_median_ratio_max is not None
            or eligibility_row.income_description is not None
        ):
            income = IncomeCondition(
                median_income_ratio_max=eligibility_row.income_median_ratio_max,
                description=eligibility_row.income_description,
            )
        eligibility = Eligibility(
            age_restriction_type=AgeRestrictionType(eligibility_row.age_restriction_type),
            min_age=eligibility_row.min_age,
            max_age=eligibility_row.max_age,
            education_levels=[
                EducationLevel(child.education_level) for child in eligibility_row.education_levels
            ],
            employment_statuses=[
                EmploymentStatus(child.employment_status)
                for child in eligibility_row.employment_statuses
            ],
            experience_type=(
                ExperienceType(eligibility_row.experience_type)
                if eligibility_row.experience_type is not None
                else None
            ),
            min_experience_years=eligibility_row.min_experience_years,
            income_condition=income,
            additional_conditions=list(eligibility_row.additional_conditions or []),
        )

    benefits_row = row.benefits
    benefits = (
        Benefits()
        if benefits_row is None
        else Benefits(
            benefit_types=[BenefitType(child.benefit_type) for child in benefits_row.benefit_types],
            benefit_text=benefits_row.benefit_text,
            top_prize_amount=benefits_row.top_prize_amount,
            total_prize_amount=benefits_row.total_prize_amount,
            currency=benefits_row.currency,
        )
    )

    job_row = row.job_details
    job_details = (
        None
        if job_row is None
        else JobDetails(
            employment_types=[
                EmploymentType(child.employment_type) for child in job_row.employment_types
            ],
            job_roles=list(job_row.job_roles or []),
            salary_min=job_row.salary_min,
            salary_max=job_row.salary_max,
            salary_type=job_row.salary_type,
        )
    )

    return Opportunity(
        opportunity_id=row.id,
        type=OpportunityType(row.type),
        title=row.title,
        period=Period(
            period_type=PeriodType(row.period_type),
            application_start_date=row.application_start_date,
            application_end_date=row.application_end_date,
            activity_start_date=row.activity_start_date,
            activity_end_date=row.activity_end_date,
            raw_period_text=row.raw_period_text,
        ),
        sources=[
            OpportunitySource(
                source=child.source,
                source_native_id=child.source_native_id,
                source_url=child.source_url,
                raw_ref=child.raw_ref,
                first_collected_at=child.first_collected_at,
                last_seen_at=child.last_seen_at,
                deduplication_confidence=child.deduplication_confidence,
                refined_from_content_hash=child.refined_from_content_hash,
            )
            for child in row.sources
        ],
        summary=row.summary,
        summary_source=(
            SummarySource(row.summary_source) if row.summary_source is not None else None
        ),
        description=row.description,
        organizations=[
            OrganizationRef(name=child.name, role=OrganizationRole(child.role))
            for child in row.organizations
        ],
        categories=[Category(child.category) for child in row.categories],
        raw_categories=list(row.raw_categories or []),
        target_groups=[TargetGroup(child.target_group) for child in row.target_groups],
        regions=[
            RegionRef(
                type=RegionType(child.type),
                country=child.country,
                sido=child.sido,
                sigungu=child.sigungu,
            )
            for child in row.regions
        ],
        activity_mode=ActivityMode(row.activity_mode),
        eligibility=eligibility,
        eligibility_rules=_rules_from_json(
            eligibility_row.rules if eligibility_row is not None else None
        ),
        benefits=benefits,
        application=Application(
            apply_method=ApplyMethod(row.apply_method),
            apply_url=row.apply_url,
            official_url=row.official_url,
            documents=[DocumentRef(name=child.name, url=child.url) for child in row.documents],
        ),
        job_details=job_details,
        contact=Contact(
            department=row.contact_department,
            person_name=row.contact_person_name,
            phone=row.contact_phone,
            email=row.contact_email,
        ),
        quality=Quality(
            publish_status=PublishStatus(row.publish_status),
            quality_issues=list(row.quality_issues or []),
            extraction_confidence=row.extraction_confidence,
        ),
        evidence=[
            FieldEvidence(field_path=child.field_path, quote=child.quote) for child in row.evidence
        ],
        view_count=row.view_count,
        created_at=row.created_at,
        updated_at=row.updated_at,
        refined_by_pipeline_version=row.refined_by_pipeline_version,
        schema_version=row.schema_version,
        processing_version=row.processing_version,
    )
