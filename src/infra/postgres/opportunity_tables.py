"""
canonical Opportunity의 **관계형 저장 모델** — 테이블 정의의 단일 출처.

역할/범위: `src/core/types/opportunity/models.py`가 정의한 구조를 관계형 테이블로 앉힌다.
필드가 무엇을 뜻하는지는 그쪽 docstring이 소유하고, 여기서는 **저장 형태에 관한 결정**만 적는다 —
어떤 값을 별도 테이블로 뺐는지, 왜 그랬는지, 어떤 제약을 걸었는지.

여기는 구현체 계층이라 저장 기술을 알아도 된다. 반대로 도메인 계층은 이 파일을 import하지
않는다(레이어 규칙이 강제한다 — `scripts/checks/layer_imports.py`의 `STORAGE_DRIVERS`).

## 무엇을 자식 테이블로 뺐는가

기준은 **그 값으로 목록을 거르는가**다.

- 거르는 값(분야·지원대상·지역·학력·취업상태·혜택 종류·고용 형태)은 **자식 테이블**로 뺐다.
  행으로 있어야 인덱스를 태우고 조인으로 거를 수 있다.
- 거르지 않는 자유 문자열(원본 분류 문자열, 추가 자격 조건, 직무명, 품질 사유)은 **JSON 칼럼**에
  둔다. 행으로 빼봐야 조회할 일이 없고 테이블만 늘어난다.

## 왜 식별자가 서비스 발급 UUID인가

같은 공고가 사이트마다 다른 ID를 갖는다. 그중 하나를 식별자로 삼으면 그 사이트가 사라질 때
식별자가 무너진다. 대신 `opportunity_sources`의 (소스, 원본 ID) 쌍에 유일 제약을 걸어, 재수집이
같은 기회를 다시 찾는 열쇠로 쓴다.

## 모집 상태 칼럼이 없는 이유

상태는 기간에서 계산한다. 칼럼으로 두면 어제 모집중이던 공고가 오늘도 모집중으로 남는다.
기간으로 거르는 조회는 날짜 칼럼에 걸린 인덱스로 처리한다.
"""

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import (
    Enum as SaEnum,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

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
from src.core.types.persistence.schema_versions import (
    CURRENT_PROCESSING_VERSION,
    CURRENT_SCHEMA_VERSION,
)


class Base(DeclarativeBase):
    """모든 테이블의 공통 기반. Alembic이 이 클래스의 메타데이터에서 마이그레이션을 만든다."""


def _enum_column(enum_cls: type, name: str) -> SaEnum:
    """파이썬 ENUM을 그대로 DB ENUM 타입으로 쓴다.

    값 목록을 DB에도 제약으로 새겨서, 애플리케이션을 거치지 않는 쓰기(수동 SQL, 이관 스크립트)도
    허용 값 밖의 문자열을 넣지 못하게 한다. `values_callable`을 주는 이유는 지정하지 않으면
    SQLAlchemy가 멤버의 **이름**을 쓰기 때문이다 — 우리는 이름과 값을 같게 두므로 지금은 결과가
    같지만, 그 규칙이 깨져도 저장되는 것은 항상 값이어야 한다.
    """
    return SaEnum(
        enum_cls,
        name=name,
        values_callable=lambda cls: [member.value for member in cls],
        native_enum=True,
    )


class OpportunityRow(Base):
    """기회 하나 — 여러 사이트에 올라온 같은 공고를 하나로 본 단위."""

    __tablename__ = "opportunities"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    type: Mapped[OpportunityType] = mapped_column(_enum_column(OpportunityType, "opportunity_type"))
    title: Mapped[str] = mapped_column(String(500))

    summary: Mapped[str | None] = mapped_column(Text, default=None)
    summary_source: Mapped[SummarySource | None] = mapped_column(
        _enum_column(SummarySource, "summary_source"), default=None
    )
    description: Mapped[str | None] = mapped_column(Text, default=None)

    # 기간 — 모집과 활동은 다른 축이라 네 칼럼을 각각 둔다.
    period_type: Mapped[PeriodType] = mapped_column(_enum_column(PeriodType, "period_type"))
    application_start_date: Mapped[date | None] = mapped_column(Date, default=None)
    application_end_date: Mapped[date | None] = mapped_column(Date, default=None)
    activity_start_date: Mapped[date | None] = mapped_column(Date, default=None)
    activity_end_date: Mapped[date | None] = mapped_column(Date, default=None)
    # 파싱이 틀렸을 때 되짚을 유일한 근거라 정규화 결과가 있어도 지우지 않는다.
    raw_period_text: Mapped[str | None] = mapped_column(Text, default=None)

    activity_mode: Mapped[ActivityMode] = mapped_column(
        _enum_column(ActivityMode, "activity_mode"),
        default=ActivityMode.UNKNOWN,
        server_default=ActivityMode.UNKNOWN.value,
    )

    # 지원 창구 — 모집 기간과 다른 축이라 한쪽이 비어도 다른 쪽은 유효하다.
    apply_method: Mapped[ApplyMethod] = mapped_column(
        _enum_column(ApplyMethod, "apply_method"),
        default=ApplyMethod.UNKNOWN,
        server_default=ApplyMethod.UNKNOWN.value,
    )
    apply_url: Mapped[str | None] = mapped_column(Text, default=None)
    official_url: Mapped[str | None] = mapped_column(Text, default=None)

    # 문의처 — 1:1이고 칼럼이 넷뿐이라 별도 테이블로 빼지 않는다(조인 비용만 늘어난다).
    contact_department: Mapped[str | None] = mapped_column(String(200), default=None)
    contact_person_name: Mapped[str | None] = mapped_column(String(100), default=None)
    contact_phone: Mapped[str | None] = mapped_column(String(50), default=None)
    contact_email: Mapped[str | None] = mapped_column(String(320), default=None)

    # 품질 게이트 판정 — 조회 기본 필터라 칼럼으로 둔다.
    publish_status: Mapped[PublishStatus] = mapped_column(
        _enum_column(PublishStatus, "publish_status"),
        default=PublishStatus.PUBLISHED,
        server_default=PublishStatus.PUBLISHED.value,
    )
    extraction_confidence: Mapped[float | None] = mapped_column(Float, default=None)
    # 공개를 막은 사유 코드. 거르는 값이 아니라 보여주는 값이라 JSON으로 둔다.
    quality_issues: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")

    # 원본 사이트의 분류 문자열. 우리 분류가 틀렸을 때 되짚을 근거이지 거르는 값이 아니다.
    raw_categories: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")

    # 원본 사이트가 표시한 조회수. 사이트마다 세는 기준이 달라 출처별로 더하지 않는다.
    view_count: Mapped[int | None] = mapped_column(Integer, default=None)

    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    # 마지막으로 **의미가** 바뀐 시각. 재수집만으로는 갱신하지 않는다.
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    # 이 행을 마지막으로 정제한 처리 파이프라인 버전. 정제 로직을 바꾼 사람이 상수를 올리면
    # 기존 행이 자동으로 다시 정제된다 — 그 판정이 이 값을 본다. 이 칼럼이 없으면 "버전을
    # 올리면 알아서 다시 들어온다"는 전제가 성립하지 않는다.
    refined_by_pipeline_version: Mapped[int | None] = mapped_column(Integer, default=None)
    # 이 행이 어느 구조로 쓰였는가 — 구조를 바꿨을 때 옛 행을 가려내는 유일한 근거다.
    schema_version: Mapped[int] = mapped_column(
        Integer, default=CURRENT_SCHEMA_VERSION, server_default=str(CURRENT_SCHEMA_VERSION)
    )
    processing_version: Mapped[int] = mapped_column(
        # DB 기본값은 첫 버전으로 고정한다. 버전을 적지 않은 행은 다시 처리할 대상으로 남아야 하고,
        # 상수를 따르게 하면 버전을 올릴 때마다 테이블 변경이 필요하다.
        Integer,
        default=CURRENT_PROCESSING_VERSION,
        server_default="1",
    )

    sources: Mapped[list["OpportunitySourceRow"]] = relationship(
        back_populates="opportunity", cascade="all, delete-orphan"
    )
    organizations: Mapped[list["OpportunityOrganizationRow"]] = relationship(
        cascade="all, delete-orphan"
    )
    categories: Mapped[list["OpportunityCategoryRow"]] = relationship(cascade="all, delete-orphan")
    target_groups: Mapped[list["OpportunityTargetGroupRow"]] = relationship(
        cascade="all, delete-orphan"
    )
    regions: Mapped[list["OpportunityRegionRow"]] = relationship(cascade="all, delete-orphan")
    documents: Mapped[list["OpportunityDocumentRow"]] = relationship(cascade="all, delete-orphan")
    evidence: Mapped[list["OpportunityEvidenceRow"]] = relationship(cascade="all, delete-orphan")
    eligibility: Mapped["OpportunityEligibilityRow | None"] = relationship(
        cascade="all, delete-orphan", uselist=False
    )
    benefits: Mapped["OpportunityBenefitsRow | None"] = relationship(
        cascade="all, delete-orphan", uselist=False
    )
    job_details: Mapped["OpportunityJobDetailsRow | None"] = relationship(
        cascade="all, delete-orphan", uselist=False
    )

    __table_args__ = (
        # 기간으로 거르는 조회(모집중·마감임박)가 가장 흔하다. 상태 칼럼이 없으므로 이 인덱스가
        # 그 역할을 대신한다.
        Index("idx_opportunities_application_end", "application_end_date"),
        Index("idx_opportunities_type_publish", "type", "publish_status"),
        # 모집 시작이 마감보다 늦을 수는 없다. 파서가 두 날짜를 뒤바꿔 넣는 실수를 DB가 막는다.
        CheckConstraint(
            "application_start_date IS NULL"
            " OR application_end_date IS NULL"
            " OR application_start_date <= application_end_date",
            name="ck_opportunities_application_period_order",
        ),
        CheckConstraint(
            "activity_start_date IS NULL"
            " OR activity_end_date IS NULL"
            " OR activity_start_date <= activity_end_date",
            name="ck_opportunities_activity_period_order",
        ),
        CheckConstraint(
            "extraction_confidence IS NULL OR (extraction_confidence BETWEEN 0 AND 1)",
            name="ck_opportunities_extraction_confidence_range",
        ),
    )


class OpportunitySourceRow(Base):
    """이 기회를 **어느 사이트에서 언제 봤는가**. 한 기회에 여러 건이 달린다.

    (소스, 원본 ID)에 걸린 유일 제약이 재수집의 열쇠다 — 같은 공고를 다시 수집했을 때 새 기회를
    만들지 않고 이 행을 찾아 붙인다.
    """

    __tablename__ = "opportunity_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    opportunity_id: Mapped[str] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[str] = mapped_column(String(50))
    source_native_id: Mapped[str] = mapped_column(String(200))
    source_url: Mapped[str | None] = mapped_column(Text, default=None)
    # 문서 저장소에 보존된 원문을 가리킨다. 원문 자체를 복사하지 않는 이유는 모듈 docstring 참고.
    raw_ref: Mapped[str | None] = mapped_column(String(300), default=None)
    first_collected_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    deduplication_confidence: Mapped[float | None] = mapped_column(Float, default=None)
    # 이 출처의 원문을 마지막으로 정제했을 때의 내용 해시. 출처마다 원문이 따로 바뀌므로
    # 기회 전체가 아니라 출처마다 들고 있어야 한다.
    refined_from_content_hash: Mapped[str | None] = mapped_column(String(100), default=None)

    opportunity: Mapped[OpportunityRow] = relationship(back_populates="sources")

    __table_args__ = (
        UniqueConstraint("source", "source_native_id", name="uq_opportunity_sources_native"),
        CheckConstraint(
            "deduplication_confidence IS NULL OR (deduplication_confidence BETWEEN 0 AND 1)",
            name="ck_opportunity_sources_dedup_confidence_range",
        ),
    )


class OpportunityOrganizationRow(Base):
    """공고에 관여한 기관 하나와 그 역할."""

    __tablename__ = "opportunity_organizations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    opportunity_id: Mapped[str] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(300))
    role: Mapped[OrganizationRole] = mapped_column(_enum_column(OrganizationRole, "org_role"))


class OpportunityCategoryRow(Base):
    """분야 하나. 목록을 거르는 값이라 행으로 둔다."""

    __tablename__ = "opportunity_categories"

    opportunity_id: Mapped[str] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), primary_key=True
    )
    category: Mapped[Category] = mapped_column(_enum_column(Category, "category"), primary_key=True)


class OpportunityTargetGroupRow(Base):
    """지원 대상 하나. 목록을 거르는 값이라 행으로 둔다."""

    __tablename__ = "opportunity_target_groups"

    opportunity_id: Mapped[str] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), primary_key=True
    )
    target_group: Mapped[TargetGroup] = mapped_column(
        _enum_column(TargetGroup, "target_group"), primary_key=True
    )


class OpportunityRegionRow(Base):
    """지역 하나. `type`이 이 지역이 무엇을 뜻하는지 가른다(자격 요건·활동지·근무지).

    같은 시도라도 용도가 다르면 다른 행이다 — 그래서 `type`이 기본키에 들어간다.
    """

    __tablename__ = "opportunity_regions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    opportunity_id: Mapped[str] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), index=True
    )
    type: Mapped[RegionType] = mapped_column(_enum_column(RegionType, "region_type"))
    country: Mapped[str] = mapped_column(String(2), default="KR", server_default="KR")
    sido: Mapped[str | None] = mapped_column(String(30), default=None)
    # 시군구는 수가 많고 행정구역 개편으로 바뀌어서 목록으로 고정하지 않는다.
    sigungu: Mapped[str | None] = mapped_column(String(50), default=None)

    __table_args__ = (
        # 기본 UNIQUE는 NULL을 서로 다른 값으로 취급해서, sido/sigungu가 비어 있는
        # "전국 대상" 행이 몇 번이든 중복 삽입된다. `NULLS NOT DISTINCT`로 NULL도 같은 값으로
        # 보게 해야 중복이 실제로 막힌다.
        UniqueConstraint(
            "opportunity_id",
            "type",
            "sido",
            "sigungu",
            name="uq_opportunity_regions_unique",
            postgresql_nulls_not_distinct=True,
        ),
    )


class OpportunityEligibilityRow(Base):
    """지원 자격 — 기회당 한 건.

    거주 지역 요건은 여기 없다. `opportunity_regions`에 `ELIGIBILITY` 구분으로 들어간다.
    """

    __tablename__ = "opportunity_eligibility"

    opportunity_id: Mapped[str] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), primary_key=True
    )
    age_restriction_type: Mapped[AgeRestrictionType] = mapped_column(
        _enum_column(AgeRestrictionType, "age_restriction_type"),
        default=AgeRestrictionType.UNKNOWN,
        server_default=AgeRestrictionType.UNKNOWN.value,
    )
    min_age: Mapped[int | None] = mapped_column(Integer, default=None)
    max_age: Mapped[int | None] = mapped_column(Integer, default=None)
    # 경력은 자격조건에만 둔다 — 채용 상세에 두면 두 값이 어긋날 때 어느 쪽이 맞는지 모른다.
    experience_type: Mapped[ExperienceType | None] = mapped_column(
        _enum_column(ExperienceType, "experience_type"), default=None
    )
    min_experience_years: Mapped[int | None] = mapped_column(Integer, default=None)
    income_median_ratio_max: Mapped[int | None] = mapped_column(Integer, default=None)
    income_description: Mapped[str | None] = mapped_column(Text, default=None)
    # 규격화할 수 없는 조건을 버리지 않고 원문 그대로 담는다. 거르는 값이 아니라 JSON으로 둔다.
    additional_conditions: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default="[]"
    )
    # 판정 엔진이 평가하는 규칙 트리. 구조가 재귀적이라 관계로 펴면 조회가 오히려 어려워진다.
    rules: Mapped[dict[str, Any] | None] = mapped_column(JSONB, default=None)

    education_levels: Mapped[list["OpportunityEducationLevelRow"]] = relationship(
        cascade="all, delete-orphan"
    )
    employment_statuses: Mapped[list["OpportunityEmploymentStatusRow"]] = relationship(
        cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint(
            "min_age IS NULL OR max_age IS NULL OR min_age <= max_age",
            name="ck_opportunity_eligibility_age_order",
        ),
        CheckConstraint(
            "min_age IS NULL OR min_age >= 0",
            name="ck_opportunity_eligibility_min_age_non_negative",
        ),
        CheckConstraint(
            "min_experience_years IS NULL OR min_experience_years >= 0",
            name="ck_opportunity_eligibility_experience_non_negative",
        ),
    )


class OpportunityEducationLevelRow(Base):
    """학력 조건 하나. 거르는 값이라 행으로 둔다."""

    __tablename__ = "opportunity_education_levels"

    opportunity_id: Mapped[str] = mapped_column(
        ForeignKey("opportunity_eligibility.opportunity_id", ondelete="CASCADE"), primary_key=True
    )
    education_level: Mapped[EducationLevel] = mapped_column(
        _enum_column(EducationLevel, "education_level"), primary_key=True
    )


class OpportunityEmploymentStatusRow(Base):
    """취업 상태 조건 하나. 거르는 값이라 행으로 둔다."""

    __tablename__ = "opportunity_employment_statuses"

    opportunity_id: Mapped[str] = mapped_column(
        ForeignKey("opportunity_eligibility.opportunity_id", ondelete="CASCADE"), primary_key=True
    )
    employment_status: Mapped[EmploymentStatus] = mapped_column(
        _enum_column(EmploymentStatus, "employment_status"), primary_key=True
    )


class OpportunityBenefitsRow(Base):
    """혜택 — 기회당 한 건. 금액은 여기에만 있다."""

    __tablename__ = "opportunity_benefits"

    opportunity_id: Mapped[str] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), primary_key=True
    )
    # 금액을 뽑아내지 못해도 원문 문구는 반드시 남긴다.
    benefit_text: Mapped[str | None] = mapped_column(Text, default=None)
    top_prize_amount: Mapped[int | None] = mapped_column(BigInteger, default=None)
    total_prize_amount: Mapped[int | None] = mapped_column(BigInteger, default=None)
    currency: Mapped[str] = mapped_column(String(3), default="KRW", server_default="KRW")

    benefit_types: Mapped[list["OpportunityBenefitTypeRow"]] = relationship(
        cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint(
            "top_prize_amount IS NULL OR top_prize_amount >= 0",
            name="ck_opportunity_benefits_top_prize_non_negative",
        ),
        CheckConstraint(
            "total_prize_amount IS NULL OR total_prize_amount >= 0",
            name="ck_opportunity_benefits_total_prize_non_negative",
        ),
    )


class OpportunityBenefitTypeRow(Base):
    """혜택 종류 하나. 거르는 값이라 행으로 둔다."""

    __tablename__ = "opportunity_benefit_types"

    opportunity_id: Mapped[str] = mapped_column(
        ForeignKey("opportunity_benefits.opportunity_id", ondelete="CASCADE"), primary_key=True
    )
    benefit_type: Mapped[BenefitType] = mapped_column(
        _enum_column(BenefitType, "benefit_type"), primary_key=True
    )


class OpportunityDocumentRow(Base):
    """제출 서류나 첨부 파일 하나."""

    __tablename__ = "opportunity_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    opportunity_id: Mapped[str] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(300))
    url: Mapped[str | None] = mapped_column(Text, default=None)


class OpportunityJobDetailsRow(Base):
    """채용·인턴에만 있는 일자리 속성 — 기회당 한 건. 경력 조건은 자격조건이 갖는다."""

    __tablename__ = "opportunity_job_details"

    opportunity_id: Mapped[str] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), primary_key=True
    )
    # 직무명은 표준 목록으로 고정하기엔 너무 다양하고 사이트마다 표기가 다르다.
    job_roles: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    salary_min: Mapped[int | None] = mapped_column(BigInteger, default=None)
    salary_max: Mapped[int | None] = mapped_column(BigInteger, default=None)
    salary_type: Mapped[str | None] = mapped_column(String(20), default=None)

    employment_types: Mapped[list["OpportunityEmploymentTypeRow"]] = relationship(
        cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max",
            name="ck_opportunity_job_details_salary_order",
        ),
    )


class OpportunityEmploymentTypeRow(Base):
    """고용 형태 하나. 거르는 값이라 행으로 둔다."""

    __tablename__ = "opportunity_employment_types"

    opportunity_id: Mapped[str] = mapped_column(
        ForeignKey("opportunity_job_details.opportunity_id", ondelete="CASCADE"), primary_key=True
    )
    employment_type: Mapped[EmploymentType] = mapped_column(
        _enum_column(EmploymentType, "employment_type"), primary_key=True
    )


class OpportunityEvidenceRow(Base):
    """AI가 채운 값 하나의 근거 문장.

    근거 없는 확정을 허용하지 않기 위한 장치다. 값만 저장하면 그것이 원문에 실제로 있던 것인지
    모델이 지어낸 것인지 나중에 구분할 수 없다.
    """

    __tablename__ = "opportunity_evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    opportunity_id: Mapped[str] = mapped_column(
        ForeignKey("opportunities.id", ondelete="CASCADE"), index=True
    )
    field_path: Mapped[str] = mapped_column(String(100))
    quote: Mapped[str] = mapped_column(Text)
