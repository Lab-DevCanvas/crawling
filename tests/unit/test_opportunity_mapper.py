"""
도메인 `Opportunity` ↔ 관계형 행 변환의 **왕복 테스트** — 실제 DB 없이 돈다.

## 왜 왕복인가

`tests/unit/test_opportunity_storage_contract.py`는 "모든 도메인 필드에 저장할 자리가 있는가"를
본다. 자리가 있어도 **변환이 그 자리에 넣지 않으면** 값은 사라지고, 계약 테스트는 통과한다.
그래서 도메인 → 행 → 도메인을 돌려 원본과 같은지 본다 — 어느 필드를 옮기다 빠뜨리면 여기서
드러난다.

빈 기회와 값이 전부 채워진 기회를 둘 다 돈다. 빈 쪽만 돌면 옮기지 않은 필드가 기본값과 같아
차이가 안 나고, 채운 쪽만 돌면 "값이 없을 때 기본값으로 되돌아오는가"를 놓친다.
"""

import dataclasses
from datetime import UTC, date, datetime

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
from src.infra.postgres.opportunity_mapper import to_domain, to_row

_ID = "0f9c1d6e-0000-4000-8000-000000000000"


def _minimal() -> Opportunity:
    return Opportunity(
        opportunity_id=_ID,
        type=OpportunityType.CONTEST,
        title="예시 공모전",
        period=Period(period_type=PeriodType.UNSPECIFIED),
        sources=[OpportunitySource(source="linkareer", source_native_id="1")],
    )


def _fully_populated() -> Opportunity:
    """모든 필드에 기본값과 다른 값을 넣는다 — 옮기다 빠뜨린 필드가 드러나게."""
    return Opportunity(
        opportunity_id=_ID,
        type=OpportunityType.JOB,
        title="백엔드 엔지니어 채용",
        period=Period(
            period_type=PeriodType.FIXED,
            application_start_date=date(2026, 9, 1),
            application_end_date=date(2026, 9, 30),
            activity_start_date=date(2026, 10, 1),
            activity_end_date=date(2026, 12, 31),
            raw_period_text="2026.09.01 ~ 09.30",
        ),
        sources=[
            OpportunitySource(
                source="saramin",
                source_native_id="12345",
                source_url="https://example.test/12345",
                raw_ref="saramin:12345:v3",
                first_collected_at=datetime(2026, 9, 1, tzinfo=UTC),
                last_seen_at=datetime(2026, 9, 20, tzinfo=UTC),
                deduplication_confidence=0.91,
                refined_from_content_hash="sha256:abc",
            ),
            OpportunitySource(source="jobkorea", source_native_id="67890"),
        ],
        summary="요약",
        summary_source=SummarySource.AI,
        description="상세 내용",
        organizations=[
            OrganizationRef(name="예시 기업", role=OrganizationRole.EMPLOYER),
            OrganizationRef(name="예시 재단", role=OrganizationRole.SPONSOR),
        ],
        categories=[Category.AI, Category.SOFTWARE],
        raw_categories=["IT·소프트웨어"],
        target_groups=[TargetGroup.JOB_SEEKER, TargetGroup.UNIVERSITY_STUDENT],
        regions=[
            RegionRef(type=RegionType.WORK, sido="SEOUL", sigungu="강남구"),
            RegionRef(type=RegionType.ELIGIBILITY, sido="BUSAN"),
        ],
        activity_mode=ActivityMode.HYBRID,
        eligibility=Eligibility(
            age_restriction_type=AgeRestrictionType.RANGE,
            min_age=19,
            max_age=34,
            education_levels=[EducationLevel.BACHELOR, EducationLevel.MASTER],
            employment_statuses=[EmploymentStatus.UNEMPLOYED],
            experience_type=ExperienceType.ENTRY,
            min_experience_years=0,
            income_condition=IncomeCondition(median_income_ratio_max=150, description="중위 150%"),
            additional_conditions=["대한민국 국적"],
        ),
        eligibility_rules=EligibilityRuleSet(
            groups=[
                EligibilityRuleGroup(
                    conditions=[
                        EligibilityCondition(
                            field_name="age",
                            operator="BETWEEN",
                            value=[19, 34],
                            negate=False,
                            evidence="만 19~34세",
                        )
                    ]
                )
            ],
            manual_checks=["전공 적합성"],
        ),
        benefits=Benefits(
            benefit_types=[BenefitType.CASH, BenefitType.EMPLOYMENT],
            benefit_text="총 상금 1,000만원",
            top_prize_amount=5_000_000,
            total_prize_amount=10_000_000,
            currency="KRW",
        ),
        application=Application(
            apply_method=ApplyMethod.ONLINE,
            apply_url="https://example.test/apply",
            official_url="https://example.test",
            documents=[DocumentRef(name="지원서", url="https://example.test/form.hwp")],
        ),
        job_details=JobDetails(
            employment_types=[EmploymentType.FULL_TIME],
            job_roles=["SOFTWARE_ENGINEER"],
            salary_min=40_000_000,
            salary_max=60_000_000,
            salary_type="ANNUAL",
        ),
        contact=Contact(
            department="인사팀",
            person_name="담당자",
            phone="02-0000-0000",
            email="hr@example.test",
        ),
        quality=Quality(
            publish_status=PublishStatus.REVIEW_REQUIRED,
            quality_issues=["LOW_CONFIDENCE"],
            extraction_confidence=0.72,
        ),
        evidence=[FieldEvidence(field_path="eligibility.min_age", quote="만 19세 이상")],
        view_count=714,
        created_at=datetime(2026, 9, 1, tzinfo=UTC),
        updated_at=datetime(2026, 9, 20, tzinfo=UTC),
        refined_by_pipeline_version=1,
    )


def test_round_trip_preserves_a_fully_populated_opportunity():
    """값이 전부 채워진 기회를 옮기고 되돌려 원본과 같은지 본다 — 빠뜨린 필드가 여기서 드러난다."""
    original = _fully_populated()

    restored = to_domain(to_row(original))

    assert dataclasses.asdict(restored) == dataclasses.asdict(original)


def test_round_trip_preserves_a_minimal_opportunity():
    """값이 없을 때 기본값으로 되돌아오는지 — 옮기지 않은 필드를 기본값이 가려주지 않게."""
    original = _minimal()

    restored = to_domain(to_row(original))

    assert dataclasses.asdict(restored) == dataclasses.asdict(original)


def test_enum_values_survive_as_enum_members_not_plain_strings():
    """되돌린 값이 문자열이면 호출부의 `is` 비교와 분기가 조용히 틀어진다."""
    restored = to_domain(to_row(_fully_populated()))

    assert restored.type is OpportunityType.JOB
    assert restored.categories[0] is Category.AI
    assert restored.eligibility.education_levels[0] is EducationLevel.BACHELOR
    assert restored.quality.publish_status is PublishStatus.REVIEW_REQUIRED


def test_rule_tree_survives_as_dataclasses():
    """규칙 트리는 JSON을 거치므로 되돌릴 때 감싸지 않으면 dict가 된다 — 타입은 통과하고
    순회하는 쪽에서 속성 접근이 터진다."""
    restored = to_domain(to_row(_fully_populated()))

    rules = restored.eligibility_rules
    assert rules is not None
    condition = rules.groups[0].conditions[0]
    assert isinstance(condition, EligibilityCondition)
    assert condition.field_name == "age"
    assert condition.value == [19, 34]


def test_job_details_absent_stays_absent():
    """채용이 아닌 기회에 빈 채용 상세가 생기면 "정보 없음"과 "해당 없음"이 같아 보인다."""
    restored = to_domain(to_row(_minimal()))

    assert restored.job_details is None


def test_every_domain_field_differs_from_default_in_the_populated_fixture():
    """위 왕복 테스트가 실제로 의미를 갖는지 확인한다.

    픽스처의 어떤 필드가 기본값과 같으면, 변환이 그 필드를 옮기지 않아도 왕복이 통과한다 —
    테스트가 통과하는데 값은 사라지는 상태다.
    """
    populated = dataclasses.asdict(_fully_populated())
    defaults = dataclasses.asdict(_minimal())

    # 값을 넣어도 왕복이 성립할 수 없는 필드는 제외한다 — 이유는 각각 다르다.
    exempt = {
        # 식별자와 버전 상수는 픽스처가 같은 값을 쓰는 것이 정상이다.
        "opportunity_id",
        "schema_version",
        "processing_version",
        # 저장 칼럼이 아직 없다. 값을 넣으면 왕복에서 사라져 오히려 왕복 테스트가 깨진다 —
        # 그 사실은 아래 전용 테스트가 드러낸다.
        "embedding",
    }
    same = [name for name in populated if name not in exempt and populated[name] == defaults[name]]
    assert same == [], (
        f"픽스처가 기본값과 같은 필드: {same} — 다른 값을 넣어야 왕복이 의미를 갖는다"
    )


def test_embedding_is_not_persisted_yet():
    """의미 검색용 벡터는 저장 칼럼이 없어 왕복에서 사라진다.

    지금은 채우는 코드가 없으므로 실제 손실이 아니지만, 그 사실을 테스트로 드러내 둔다 —
    채우기로 결정하는 날 이 테스트가 먼저 실패해 "저장 자리를 먼저 만들라"고 알려준다.
    숨겨 두면 값을 채운 뒤에야 사라지는 것을 알게 된다.
    """
    with_embedding = dataclasses.replace(_minimal(), embedding=[0.1, 0.2, 0.3])

    restored = to_domain(to_row(with_embedding))

    assert restored.embedding is None
