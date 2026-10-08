"""
canonical Opportunity의 **필드 구조** 단일 출처.

역할/범위: "Opportunity가 어떤 값을 갖는가"를 여기서만 정의한다. 값의 **허용 목록**은 같은 폴더
`enums.py`가 소유하고(값 목록을 여기 다시 적지 않는다), 이 구조를 관계형 저장소에 어떻게 앉히는지는
저장 계층이 갖는다 — 이 파일은 저장 기술을 모른다.

## 왜 dataclass인가

순수 파이썬이라 API 서버 없이 실행되는 배치·수집 경로에서도 그대로 쓸 수 있고, 저장 모델과 응답
스키마 어느 쪽에도 묶이지 않는다. 같은 이유로 이 파일은 `pydantic`도 ORM도 import하지 않는다.

## 저장하지 않는 값

`OpportunityStatus`는 필드가 아니다 — `compute_status()`가 기간에서 계산한다. 저장하면 어제
`OPEN`이던 공고가 오늘도 `OPEN`으로 남는다.

## 원문을 여기 담지 않는 이유

원본 응답은 사이트마다 구조가 달라 고정할 수 없다. 그래서 원문은 문서 저장소에 그대로 두고,
`OpportunitySource.raw_ref`가 그것을 가리키기만 한다. 파서 수정·재추출·검증에 원문이 필요하다는
요구는 그 참조로 충족되고, 이미 있는 원문 버전 이력과 롤백도 그대로 쓸 수 있다.

## 한 사실은 한 자리에만

구조를 짜면서 지킨 원칙이다. 지역은 `regions` 한 곳에만 두고 용도(자격/활동/근무)는
`RegionRef.type`으로 가른다. 경력 조건은 자격조건에만 두고 채용 상세에는 두지 않는다 — 경력은
"지원할 수 있는가"의 조건이고 채용 상세는 일자리 자체의 속성이다. 학력·취업상태·소득도 자격조건
안에만 있고, 상금 금액은 혜택 안에만 있다.
"""

from dataclasses import dataclass, field
from datetime import date, datetime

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
    OpportunityStatus,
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


@dataclass
class Period:
    """모집 기간과 활동 기간 — **다른 축이라 함께 두되 섞지 않는다.**

    모집이 끝난 뒤에 활동이 시작되는 것이 보통이라, 둘을 한 쌍의 날짜로 합치면 "언제까지
    지원하면 되는가"와 "언제 활동하는가"를 구분할 수 없다.
    """

    period_type: PeriodType
    application_start_date: date | None = None
    application_end_date: date | None = None
    activity_start_date: date | None = None
    activity_end_date: date | None = None
    # 원문의 기간 표기를 그대로 보존한다("상시모집", "채용 시 마감" 등). 파싱이 틀렸을 때
    # 근거를 되짚을 수 있는 유일한 값이라 정규화 결과가 있어도 지우지 않는다.
    raw_period_text: str | None = None


@dataclass
class OrganizationRef:
    """공고에 관여한 기관 하나와 그 역할. 주최·주관·후원이 다른 기관일 수 있어 배열로 둔다."""

    name: str
    role: OrganizationRole


@dataclass
class RegionRef:
    """지역 하나. `type`이 이 지역이 무엇을 뜻하는지 가른다(자격 요건인지 활동지인지 근무지인지).

    `sido`는 정해진 코드값이고 `sigungu`는 자유 문자열이다 — 시군구는 수가 많고 행정구역 개편으로
    바뀌어서 목록으로 고정하면 그 목록이 먼저 낡는다.
    """

    type: RegionType
    country: str = "KR"
    sido: str | None = None
    sigungu: str | None = None


@dataclass
class IncomeCondition:
    """소득 요건. 기준중위소득 비율로 표현되는 경우가 대부분이라 그 형태를 기본으로 둔다."""

    median_income_ratio_max: int | None = None  # 예: 150 = 기준중위소득 150% 이하
    description: str | None = None  # 비율로 표현할 수 없는 소득 요건의 원문 서술


@dataclass
class Eligibility:
    """**지원할 수 있는가**의 조건 — 원문에서 뽑아낸 사실을 구조화한 것.

    판정 규칙 트리(`EligibilityRuleSet`)와 다르다. 이쪽은 "만 19~34세"라는 사실이고, 그쪽은
    엔진이 평가하는 조건식이다. 사실에서 규칙을 만들 수는 있지만 반대는 안 되므로 둘 다 둔다.

    거주 지역 요건은 여기 두지 않는다 — `Opportunity.regions`에 `ELIGIBILITY` 구분으로 들어간다.
    """

    age_restriction_type: AgeRestrictionType = AgeRestrictionType.UNKNOWN
    min_age: int | None = None
    max_age: int | None = None
    education_levels: list[EducationLevel] = field(default_factory=list)
    employment_statuses: list[EmploymentStatus] = field(default_factory=list)
    experience_type: ExperienceType | None = None
    min_experience_years: int | None = None
    income_condition: IncomeCondition | None = None
    # 규격화할 수 없는 조건을 버리지 않고 원문 그대로 담는다("팀원 중 대학생 1명 이상" 등).
    # 자동 판정은 못 하지만 사람에게는 보여줘야 한다.
    additional_conditions: list[str] = field(default_factory=list)


@dataclass
class EligibilityCondition:
    """판정 규칙 트리의 잎 하나 — 조건 하나에 대한 비교식."""

    field_name: str  # 어떤 축을 보는가(나이·지역·학력·취업상태·소득·날짜)
    operator: str  # IN(허용 목록) | BETWEEN(최소·최대) | EQ(단일값)
    value: list  # operator에 따라 해석 — 항상 리스트로 통일 보관
    negate: bool = False  # True면 만족할 때 오히려 부적격
    evidence: str | None = None  # 원문에서 이 조건의 근거가 된 문장


@dataclass
class EligibilityRuleGroup:
    """AND로 묶이는 그룹 하나 — 그룹 **안의** 조건들은 OR로 묶인다."""

    conditions: list[EligibilityCondition]


@dataclass
class EligibilityRuleSet:
    """자격 판정 엔진이 평가하는 규칙. 그룹 사이는 AND다.

    `groups`가 비어 있으면 자동 판정 가능한 조건이 하나도 없다는 뜻이고, 그때는
    `manual_checks`만으로 자격을 서술한다(심사위원 재량처럼 규칙화가 원천적으로 불가능한 조건).
    """

    groups: list[EligibilityRuleGroup] = field(default_factory=list)
    manual_checks: list[str] = field(default_factory=list)


@dataclass
class Benefits:
    """혜택. 금액은 **여기에만** 둔다 — 최상위에 따로 두면 두 값이 어긋날 자리가 생긴다."""

    benefit_types: list[BenefitType] = field(default_factory=list)
    # 금액을 뽑아내지 못해도 원문 문구는 반드시 남긴다("총 상금 1,000만원 및 입사 가산점").
    benefit_text: str | None = None
    top_prize_amount: int | None = None  # 최고상 금액(원 단위)
    total_prize_amount: int | None = None  # 총 상금(원 단위)
    currency: str = "KRW"


@dataclass
class DocumentRef:
    """제출 서류나 첨부 파일 하나."""

    name: str
    url: str | None = None


@dataclass
class Application:
    """어디서 어떻게 지원하는가 — 모집 **기간**과는 다른 축이라 따로 둔다(한쪽이 비어도 다른
    쪽은 유효하다)."""

    apply_method: ApplyMethod = ApplyMethod.UNKNOWN
    apply_url: str | None = None  # 실제 신청 페이지
    official_url: str | None = None  # 기관 공식 공고 페이지
    documents: list[DocumentRef] = field(default_factory=list)


@dataclass
class JobDetails:
    """채용·인턴에만 있는 **일자리 자체의 속성**. 그 외 유형에서는 `None`이다.

    경력 조건은 여기 없다 — 자격조건(`Eligibility`)이 갖는다. 경력은 일자리의 속성이 아니라
    지원 자격이기 때문이다.
    """

    employment_types: list[EmploymentType] = field(default_factory=list)
    job_roles: list[str] = field(default_factory=list)  # 직무명은 목록으로 고정하기엔 너무 다양하다
    salary_min: int | None = None
    salary_max: int | None = None
    salary_type: str | None = None  # ANNUAL | MONTHLY | HOURLY 등 원문 표기


@dataclass
class Contact:
    """문의처. 모르면 `None`이다 — 빈 문자열을 넣지 않는다."""

    department: str | None = None
    person_name: str | None = None
    phone: str | None = None
    email: str | None = None


@dataclass
class OpportunitySource:
    """이 공고를 **어느 사이트에서 언제 봤는가**.

    한 공고가 여러 사이트에 올라오므로 배열이다. 공고의 내용(제목·기간·자격)은 Opportunity가 갖고,
    "어디서 봤는가"만 여기 있다 — 같은 공고를 세 사이트에서 봐도 내용은 한 벌이다.

    `raw_ref`는 문서 저장소에 보존된 원문을 가리킨다. 원문 자체를 여기 복사하지 않는 이유는
    모듈 docstring에 있다.
    """

    source: str  # 수집기의 소스 이름(예: "linkareer")
    source_native_id: str  # 그 사이트 안에서의 원본 ID
    source_url: str | None = None  # 그 사이트의 상세 페이지
    raw_ref: str | None = None  # 원문 식별자("<source>:<native_id>:v<n>")
    # 이 출처의 원문을 마지막으로 정제했을 때의 내용 해시. 출처마다 원문이 따로 바뀌므로
    # 기회 전체가 아니라 **출처마다** 들고 있어야 한다 — 한 출처만 바뀌었는데 전부 다시
    # 정제하거나, 반대로 바뀐 출처를 건너뛰는 일을 막는다.
    refined_from_content_hash: str | None = None
    first_collected_at: datetime | None = None
    last_seen_at: datetime | None = None
    # 이 출처를 대표 공고와 같은 것으로 묶을 때의 확신도(0~1). 자동 중복 판정이 채운다.
    deduplication_confidence: float | None = None


@dataclass
class FieldEvidence:
    """AI가 채운 값 하나의 **근거 문장**.

    근거 없는 확정을 허용하지 않기 위한 장치다. 값만 저장하면 그것이 원문에 실제로 있던 것인지
    모델이 지어낸 것인지 나중에 구분할 수 없다.
    """

    field_path: str  # 근거가 뒷받침하는 필드("eligibility.min_age" 같은 점 표기)
    quote: str  # 원문에서 그대로 인용한 문장


@dataclass
class Quality:
    """이 문서를 사용자에게 보여도 되는가, 그리고 그 판단의 근거."""

    publish_status: PublishStatus = PublishStatus.PUBLISHED
    # 공개를 막은 사유 코드 목록. 비어 있으면 막힌 이유가 없다는 뜻이다.
    quality_issues: list[str] = field(default_factory=list)
    # 추출 결과 전체에 대한 확신도(0~1). 값이 맞는가의 척도이지, 공고가 좋은가의 척도가 아니다.
    extraction_confidence: float | None = None


@dataclass
class Opportunity:
    """서비스가 다루는 **기회 하나** — 여러 사이트에 올라온 같은 공고를 하나로 본 단위.

    식별자는 서비스가 만든다. 사이트의 게시글 ID를 쓰지 않는 이유는, 같은 공고가 사이트마다 다른
    ID를 갖기 때문에 어느 하나를 고르면 그 사이트가 사라질 때 식별자가 무너지기 때문이다. 대신
    `sources`의 (소스, 원본 ID) 쌍이 재수집 때 같은 기회를 다시 찾는 열쇠가 된다.
    """

    opportunity_id: str  # 서비스가 발급한 UUID
    type: OpportunityType
    title: str
    period: Period
    sources: list[OpportunitySource]

    summary: str | None = None
    summary_source: SummarySource | None = None  # 요약을 무엇이 만들었는가
    description: str | None = None

    organizations: list[OrganizationRef] = field(default_factory=list)
    categories: list[Category] = field(default_factory=list)
    # 원본 사이트의 분류 문자열을 그대로 보존한다. 우리 분류가 틀렸을 때 되짚을 근거이자,
    # 분류 체계를 나중에 바꿀 때의 입력이다.
    raw_categories: list[str] = field(default_factory=list)
    target_groups: list[TargetGroup] = field(default_factory=list)
    regions: list[RegionRef] = field(default_factory=list)
    activity_mode: ActivityMode = ActivityMode.UNKNOWN

    eligibility: Eligibility = field(default_factory=Eligibility)
    eligibility_rules: EligibilityRuleSet | None = None
    benefits: Benefits = field(default_factory=Benefits)
    application: Application = field(default_factory=Application)
    job_details: JobDetails | None = None
    contact: Contact = field(default_factory=Contact)

    quality: Quality = field(default_factory=Quality)
    evidence: list[FieldEvidence] = field(default_factory=list)

    # 원본 사이트가 표시한 조회수. 여러 출처에 같은 공고가 있으면 합치지 않고 대표 출처의 값을
    # 쓴다 — 사이트마다 세는 기준이 달라 더한 값은 뜻을 갖지 않는다. 수집 단계에서 이미 뽑고 있다.
    view_count: int | None = None

    created_at: datetime | None = None
    updated_at: datetime | None = None  # 마지막으로 **의미가** 바뀐 시각

    # 이 기회를 마지막으로 정제한 처리 파이프라인 버전. 정제 로직을 바꾼 사람이
    # `CURRENT_PROCESSING_VERSION`을 올리면 기존 문서가 자동으로 다시 정제된다 —
    # 그 판정이 이 값을 본다(`src/core/services/refinement/versioning.py`).
    # 이 필드가 없으면 "버전을 올리면 알아서 다시 들어온다"는 전제 자체가 성립하지 않는다.
    refined_by_pipeline_version: int | None = None
    # 이 행이 어느 구조로 쓰였는가. 구조를 바꿨을 때 옛 행을 가려내는 유일한 근거다.
    schema_version: int = CURRENT_SCHEMA_VERSION
    processing_version: int = CURRENT_PROCESSING_VERSION

    # 의미 검색용 벡터. 생성에 건당 비용이 들어 지금은 채우지 않는다.
    embedding: list[float] | None = None


def compute_status(period: Period, today: date) -> OpportunityStatus:
    """기간에서 모집 상태를 계산한다 — 이 값은 **저장하지 않는다**(모듈 docstring 참고).

    원본 사이트가 주는 "접수중" 같은 표기를 쓰지 않고 날짜만 보는 이유는, 사이트마다 갱신 시점이
    달라 표기가 실제 날짜와 어긋나는 경우가 있기 때문이다.

    판정 순서에 의미가 있다. 상시 모집은 날짜와 무관하게 먼저 결정되고, 기간 미상은 날짜를 볼 수
    없으니 곧바로 `UNKNOWN`이다. 그 둘을 걸러낸 뒤에야 날짜 비교가 뜻을 갖는다.
    """
    if period.period_type is PeriodType.ALWAYS_OPEN:
        return OpportunityStatus.ALWAYS_OPEN
    if period.period_type is PeriodType.UNSPECIFIED:
        return OpportunityStatus.UNKNOWN

    start = period.application_start_date
    end = period.application_end_date
    if start is None and end is None:
        # 기간 종류는 FIXED인데 날짜가 하나도 없다 — 추출이 덜 된 상태이므로 추측하지 않는다.
        return OpportunityStatus.UNKNOWN
    if start is not None and today < start:
        return OpportunityStatus.UPCOMING
    if end is not None and today > end:
        return OpportunityStatus.CLOSED
    return OpportunityStatus.OPEN
