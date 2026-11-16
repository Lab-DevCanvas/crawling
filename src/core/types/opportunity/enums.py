"""
Opportunity 어휘(ENUM)의 **단일 출처** — 값 목록을 정의하는 유일한 지점.

역할/범위: 공고 유형·상태·분야·지원대상·혜택처럼 "정해진 값 중 하나"인 축의 허용 값을 전부
여기서 정의한다. **어느 쪽에도 값 목록을 다시 적지 않는다** — 값을 하나 더하려면 여기만 고친다.

## 지금 무엇이 이 정의를 따라오는가

| 따라오는 곳 | 무엇이 어긋남을 잡는가 |
|---|---|
| 도메인 구조(`models.py`) | 같은 모듈을 import하므로 어긋날 수 없다 |
| 관계형 저장 모델 | `tests/unit/test_postgres_schema.py`가 칼럼의 값 목록을 대조 |
| 스키마 마이그레이션의 DDL | 같은 파일이 `CREATE TYPE`의 값 목록까지 대조 |

**아직 따라오지 않는 곳**: API 응답 스키마와 클라이언트 SDK. 새 구조를 내보내는 엔드포인트가
아직 없어서다. 그 경로가 생기면 기존 응답 스키마와 같은 방식으로 이어지고, 재생성을 빠뜨리면
생성물 드리프트 검사가 잡는다(`docs/ci-cd.md`). 그 전까지는 여기 값을 바꿔도 클라이언트는 모른다.

마이그레이션 DDL을 따로 대조하는 이유: 값이 추가된 것은 **자동 생성이 원래 잡지 못한다.**
기존 타입에 값이 늘어난 것을 차이로 보지 않기 때문이다.

## 왜 `StrEnum`인가

값 자체가 문자열이라 저장·직렬화·비교에 변환이 필요 없다. 응답 스키마에 그대로 쓰면 허용 값
목록이 되고, 그것이 스펙의 `enum`으로 나가 클라이언트 타입까지 이어진다.

## 표기 규칙

값은 **영문 대문자 스네이크**다(`UNIVERSITY_STUDENT`). 한국어 값을 저장하지 않는 이유는 표시
문자열과 저장 값을 분리하기 위함이다 — 표시 문구는 바뀌어도 저장 값은 그대로여야 하고, 그래야
클라이언트가 값으로 분기할 수 있다. 이 규칙은 `tests/unit/test_opportunity_enums.py`가 강제한다.

## 저장하지 않는 축

`OpportunityStatus`는 **저장하지 않는다** — 날짜와 `PeriodType`에서 조회 시점에 계산한다.
저장하면 매일 낡기 때문이다(어제 `OPEN`이던 공고가 오늘 `CLOSED`가 되는데 저장값은 그대로다).
그래도 여기 정의하는 이유는 API 응답과 클라이언트 타입에는 그 값이 나가야 하기 때문이다.
"""

from enum import StrEnum


class OpportunityType(StrEnum):
    """공고가 **무엇인가** — 분야(`Category`)와는 다른 축이다.

    "AI 공모전"은 유형 `CONTEST`에 분야 `AI`다. 한 필드가 둘을 겸하면 둘 다 제대로 담지 못한다.
    """

    JOB = "JOB"  # 정규 채용
    INTERNSHIP = "INTERNSHIP"  # 인턴 / 체험형 인턴
    CONTEST = "CONTEST"  # 공모전 / 경진대회 / 아이디어톤
    EXTRACURRICULAR = "EXTRACURRICULAR"  # 대외활동 / 서포터즈 / 기자단
    SCHOLARSHIP = "SCHOLARSHIP"  # 장학금
    EDUCATION = "EDUCATION"  # 교육 / 부트캠프 / 훈련
    YOUTH_POLICY = "YOUTH_POLICY"  # 청년 대상 정책
    HOUSING_SUPPORT = "HOUSING_SUPPORT"  # 임대주택 / 주거비 / 전세지원
    FINANCIAL_SUPPORT = "FINANCIAL_SUPPORT"  # 지원금 / 금융 / 생활비 지원
    STARTUP_SUPPORT = "STARTUP_SUPPORT"  # 창업지원 / 사업화 / 창업자금
    WELFARE = "WELFARE"  # 일반 복지사업
    VOLUNTEERING = "VOLUNTEERING"  # 봉사활동
    EVENT = "EVENT"  # 박람회 / 행사 / 세미나
    COMMUNITY = "COMMUNITY"  # 커뮤니티 / 네트워킹
    OTHER = "OTHER"  # 분류 불가


class OpportunityStatus(StrEnum):
    """모집이 **지금 어떤 상태인가** — 저장하지 않고 날짜에서 계산한다(모듈 docstring 참고).

    원본 사이트가 주는 "접수중"이나 "D-3" 같은 표기는 그대로 쓰지 않는다. 사이트마다 갱신 시점이
    달라 실제 날짜와 어긋나는 경우가 있기 때문이다 — 날짜를 유일한 근거로 삼는다.
    """

    UPCOMING = "UPCOMING"  # 오늘 < 접수 시작일
    OPEN = "OPEN"  # 접수 시작일 <= 오늘 <= 접수 마감일
    ALWAYS_OPEN = "ALWAYS_OPEN"  # 상시 모집
    CLOSED = "CLOSED"  # 오늘 > 접수 마감일
    UNKNOWN = "UNKNOWN"  # 기간을 판단할 수 없음


class PeriodType(StrEnum):
    """기간이 **어떤 종류인가** — 이쪽은 저장한다(날짜와 함께 상태 계산의 입력이 된다)."""

    FIXED = "FIXED"  # 시작·종료 날짜가 있다
    ALWAYS_OPEN = "ALWAYS_OPEN"  # 상시 모집
    UNSPECIFIED = "UNSPECIFIED"  # 원문에서 확인 불가


class OrganizationRole(StrEnum):
    """한 공고에 관여한 기관이 **어떤 역할인가** — 주최와 주관과 후원이 다른 기관일 수 있다."""

    EMPLOYER = "EMPLOYER"  # 채용 기업
    HOST = "HOST"  # 주최
    ORGANIZER = "ORGANIZER"  # 주관
    SPONSOR = "SPONSOR"  # 후원
    SUPERVISING = "SUPERVISING"  # 정책 주관기관
    OPERATING = "OPERATING"  # 실제 운영기관
    PROVIDER = "PROVIDER"  # 복지서비스 제공기관
    OTHER = "OTHER"


class Category(StrEnum):
    """공고가 **어떤 분야인가** — 유형(`OpportunityType`)과 직교한다."""

    AI = "AI"
    SOFTWARE = "SOFTWARE"
    DATA = "DATA"
    PRODUCT = "PRODUCT"
    DESIGN = "DESIGN"
    MARKETING = "MARKETING"
    FINANCE = "FINANCE"
    BUSINESS = "BUSINESS"
    STARTUP = "STARTUP"
    MEDIA = "MEDIA"
    CONTENT = "CONTENT"
    VIDEO = "VIDEO"
    EDUCATION = "EDUCATION"
    SOCIAL = "SOCIAL"
    ENVIRONMENT = "ENVIRONMENT"
    PUBLIC = "PUBLIC"
    RESEARCH = "RESEARCH"
    ETC = "ETC"


class TargetGroup(StrEnum):
    """**누구를 위한** 공고인가 — 목록 필터로 쓰이는 축이다.

    자격조건과 다르다: 이쪽은 "대학생 대상"처럼 공고가 스스로 내건 대상이고, 자격조건은
    "만 19~34세"처럼 판정 가능한 조건이다. 같은 사실이 두 형태로 표현될 수 있지만 용도가 달라
    한쪽으로 합치지 않는다(목록 필터 대 판정).
    """

    ALL = "ALL"
    YOUTH = "YOUTH"
    MIDDLE_SCHOOL_STUDENT = "MIDDLE_SCHOOL_STUDENT"
    HIGH_SCHOOL_STUDENT = "HIGH_SCHOOL_STUDENT"
    UNIVERSITY_STUDENT = "UNIVERSITY_STUDENT"
    GRADUATE_STUDENT = "GRADUATE_STUDENT"
    JOB_SEEKER = "JOB_SEEKER"
    EMPLOYEE = "EMPLOYEE"
    FREELANCER = "FREELANCER"
    ENTREPRENEUR = "ENTREPRENEUR"
    PRE_ENTREPRENEUR = "PRE_ENTREPRENEUR"
    LOW_INCOME = "LOW_INCOME"
    DISABLED = "DISABLED"
    SENIOR = "SENIOR"
    COMPANY = "COMPANY"
    SMALL_BUSINESS = "SMALL_BUSINESS"
    OTHER = "OTHER"


class RegionType(StrEnum):
    """지역이 **무엇을 뜻하는가** — 같은 "서울"이라도 의미가 다르다.

    이 구분이 있어서 지역을 한 자리에만 둘 수 있다. 구분이 없으면 "거주 요건 지역"과 "근무지"를
    각각 다른 필드로 들고 있어야 하고, 그러면 같은 사실이 여러 자리에 흩어진다.
    """

    ELIGIBILITY = "ELIGIBILITY"  # 그 지역 거주자만 지원 가능
    ACTIVITY = "ACTIVITY"  # 실제 활동 장소
    WORK = "WORK"  # 근무지


class ActivityMode(StrEnum):
    """활동이 온라인인가 오프라인인가."""

    ONLINE = "ONLINE"
    OFFLINE = "OFFLINE"
    HYBRID = "HYBRID"
    UNKNOWN = "UNKNOWN"


class EducationLevel(StrEnum):
    """학력 조건."""

    NONE = "NONE"  # 학력 무관
    MIDDLE_SCHOOL = "MIDDLE_SCHOOL"
    HIGH_SCHOOL = "HIGH_SCHOOL"
    HIGH_SCHOOL_GRADUATE = "HIGH_SCHOOL_GRADUATE"
    UNIVERSITY_STUDENT = "UNIVERSITY_STUDENT"
    COLLEGE_STUDENT = "COLLEGE_STUDENT"
    BACHELOR = "BACHELOR"
    MASTER = "MASTER"
    PHD = "PHD"
    OTHER = "OTHER"


class EmploymentStatus(StrEnum):
    """취업 상태 조건."""

    UNEMPLOYED = "UNEMPLOYED"
    EMPLOYED = "EMPLOYED"
    SELF_EMPLOYED = "SELF_EMPLOYED"
    FREELANCER = "FREELANCER"
    STUDENT = "STUDENT"
    ANY = "ANY"


class ExperienceType(StrEnum):
    """경력 조건 — **자격조건 쪽 축**이다.

    채용 상세에 두지 않는 이유: 경력은 "지원할 수 있는가"의 조건이고, 채용 상세는 고용형태·직무·
    급여·근무지처럼 일자리 자체의 속성이다. 양쪽에 두면 어느 쪽이 맞는지 알 수 없게 된다.
    """

    ENTRY = "ENTRY"  # 신입
    EXPERIENCED = "EXPERIENCED"  # 경력
    ENTRY_OR_EXPERIENCED = "ENTRY_OR_EXPERIENCED"
    NONE = "NONE"  # 경력 무관
    UNKNOWN = "UNKNOWN"


class AgeRestrictionType(StrEnum):
    """나이 제한이 **있는지 없는지 모르는지**.

    이 축이 따로 있는 이유: 원본에 `0~0`이나 `1~99`처럼 "제한 없음"을 뜻하는 관행적 표기가 섞여
    들어온다. 그 값을 실제 나이 제한으로 저장하면 판정이 틀린다 — 숫자와 별개로 "제한이 있는가"를
    명시해 둔다.
    """

    NONE = "NONE"  # 나이 제한 없음
    RANGE = "RANGE"  # 나이 제한 있음(min/max 참고)
    UNKNOWN = "UNKNOWN"  # 확인 불가


class BenefitType(StrEnum):
    """어떤 혜택인가."""

    CASH = "CASH"
    SCHOLARSHIP = "SCHOLARSHIP"
    AWARD = "AWARD"
    CERTIFICATE = "CERTIFICATE"
    EDUCATION = "EDUCATION"
    MENTORING = "MENTORING"
    INTERNSHIP = "INTERNSHIP"
    EMPLOYMENT = "EMPLOYMENT"
    EMPLOYMENT_BENEFIT = "EMPLOYMENT_BENEFIT"  # 입사지원 가산점 등
    GOODS = "GOODS"
    HOUSING = "HOUSING"
    LOAN = "LOAN"
    SUBSIDY = "SUBSIDY"
    NETWORKING = "NETWORKING"
    OTHER = "OTHER"


class ApplyMethod(StrEnum):
    """어떻게 지원하는가."""

    ONLINE = "ONLINE"
    EMAIL = "EMAIL"
    OFFLINE = "OFFLINE"
    POST = "POST"
    PHONE = "PHONE"
    VISIT = "VISIT"
    OTHER = "OTHER"
    UNKNOWN = "UNKNOWN"


class EmploymentType(StrEnum):
    """고용 형태 — 채용 상세 쪽 축이다(경력은 자격조건이 갖는다)."""

    FULL_TIME = "FULL_TIME"
    CONTRACT = "CONTRACT"
    INTERN = "INTERN"
    PART_TIME = "PART_TIME"
    FREELANCE = "FREELANCE"
    OTHER = "OTHER"


class SummarySource(StrEnum):
    """요약을 **무엇이 만들었는가**.

    요약 필드를 하나만 두기 위한 축이다. "사람이 쓴 요약"과 "AI가 만든 요약"을 각각 다른 필드로
    두면 조회하는 쪽이 매번 둘 중 무엇을 쓸지 정해야 한다 — 값은 한 자리에 두고 출처만 표시한다.
    """

    SOURCE = "SOURCE"  # 원본 사이트가 제공한 요약
    RULE = "RULE"  # 규칙 기반 파서가 만든 요약
    AI = "AI"  # AI가 생성한 요약


class PublishStatus(StrEnum):
    """품질 게이트 판정 — 사용자에게 보여도 되는가."""

    PUBLISHED = "PUBLISHED"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"


# 개편 전 분류값 → 새 공고 유형. 이관이 이 표를 쓴다.
#
# 개편 전에는 분류가 8종뿐이었고 그 값이 유형과 분야를 겸했다. 8종은 전부 유형 쪽으로 1:1
# 대응되므로 이관에 판단이 필요 없다 — 반대로 새로 생긴 유형(교육·금융지원·복지·봉사·행사·
# 커뮤니티·기타)은 이 표로 채울 수 없고 AI 재분류가 필요하다(`docs/limitations.md`).
#
# 이 표가 기존 분류를 빠짐없이 덮는지는 `tests/unit/test_opportunity_enums.py`가 검증한다 —
# 하나라도 빠지면 그 문서가 이관에서 유형 없이 남는다.
#: 검색에서 **걸러낼 수 있는** 분류 값. 위 8종에 옛 값 하나를 더한 집합이다.
#:
#: 왜 옛 값이 들어 있는가: 원장에는 이관 전 분류가 남은 문서가 있고(`government-policy`),
#: 사용자가 그 값으로 거를 수 있어야 그 문서들이 검색에서 사라지지 않는다. 이관이 끝나면 여기서
#: 지운다.
#:
#: 왜 한곳에 모으는가: 이 집합이 두 곳에 있었다 — 질문 해석이 고를 수 있는 값과 정책이 받아들이는
#: 값. 둘이 갈리면 **한쪽은 고를 수 없고 다른 쪽은 받아들이는 값**이 생기고, 그 값으로 거르려는
#: 질문은 필터가 조용히 사라진 채 돈다. 어긋남은 `tests/unit/test_opportunity_enums.py`가 막는다.
SEARCH_FILTER_CATEGORIES: frozenset[str] = frozenset(
    {
        "contest",
        "activity",
        "job",
        "internship",
        "scholarship",
        "youth-policy",
        "government-policy",
        "housing",
        "startup-support",
    }
)

LEGACY_CATEGORY_TO_TYPE: dict[str, OpportunityType] = {
    "contest": OpportunityType.CONTEST,
    "activity": OpportunityType.EXTRACURRICULAR,
    "job": OpportunityType.JOB,
    "internship": OpportunityType.INTERNSHIP,
    "scholarship": OpportunityType.SCHOLARSHIP,
    "youth-policy": OpportunityType.YOUTH_POLICY,
    "housing": OpportunityType.HOUSING_SUPPORT,
    "startup-support": OpportunityType.STARTUP_SUPPORT,
}
