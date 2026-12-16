"""
Collector 원본 아이템 → canonical Opportunity 변환(규칙만, AI 호출 없음).

역할/범위: 등록된 소스마다 원본 필드를 `src/core/types/opportunity/models.py`의 구조로 옮기는
함수와 그 등록표(`CANONICAL_MAPPERS`)를 갖는다. 어떤 출처가 어떤 필드를 채우는지의 **계약**은
이 파일이 아니라 옆 파일 `canonical_coverage.py`가 소유한다.

## 왜 옆 파일의 표를 import하지 않는가

변환이 그 표를 읽어 자기 출력을 만들면, "표와 변환 결과가 일치한다"는 검증이 스스로를 증명하는
동어반복이 된다. 그래서 표는 **독립된 선언**으로 두고, 둘이 어긋나는지는
`tests/unit/test_canonical_mapping.py`가 양방향으로 대조한다 — 선언에 없는 필드를 채우면 실패하고,
선언이 주장하는 필드를 아무 원본에서도 채우지 못하면 실패한다.

## 왜 `collection/` 안에 두는가

이 변환은 원본 필드명을 고정 구조로 옮기는 **규칙 정규화**이고, 그것은 옆 파일
`schema_mapping.py`가 이미 하고 있는 일과 같은 성격의 작업이다(대상 구조만 다르다). 새 최상위
위치를 만들면 "원본을 고정 구조로 옮기는 코드"가 두 폴더로 갈라져, 소스를 하나 추가할 때 어디를
고쳐야 하는지가 흐려진다.

## 기존 경로를 건드리지 않는다

제목·요약·원문 주소 같은 `common_activities`의 기본 필드는 `schema_mapping.py`가 그대로 만든다.
기관·지역·혜택·자격조건처럼 원본의 구조화된 값에서 확정되는 필드는 이 파일의 결과를
`structured_fields.py`가 옮겨 같은 문서에 넣는다. 두 경로가 같은 항목을 가리키는지는
`tests/unit/test_canonical_mapping.py`가 식별 필드로 고정한다.

## AI 없이 채울 수 있는 것만 채운다

지금 이 저장소에는 모델을 호출할 수단이 없다. 그래서 해석이 필요한 값(분야, 지원대상 enum,
서술형 자격조건의 판정 규칙, 활동 방식, 근거 문장)은 **비워 둔다** — 비어 있다는 사실 자체가 옆 파일의 표에
사유와 함께 적혀 있어서, "빠뜨린 것"과 "아직 채울 수단이 없는 것"이 구분된다.

## 모르는 값을 그럴듯한 값으로 바꾸지 않는다

원본에서 확인되지 않은 지역을 전국으로, 확인되지 않은 나이 제한을 "제한 없음"으로 적으면 그
추측이 판정에 그대로 쓰인다. 어느 쪽도 하지 않고 비워 둔다 — 비어 있는 것은 뒤에서 채울 수
있지만, 틀린 값으로 채워진 것은 틀렸다는 사실 자체가 드러나지 않는다.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime

from src.collectors.government_policy.youthcenter import codes as youth_codes
from src.collectors.period import judge_period, parse_date_flexible
from src.core.services.refinement.value_normalization import (
    REGION_NAMES,
    normalize_regions,
    regions_in_texts,
)
from src.core.types.opportunity.enums import (
    LEGACY_CATEGORY_TO_TYPE,
    AgeRestrictionType,
    EmploymentType,
    ExperienceType,
    OrganizationRole,
    PeriodType,
    RegionType,
    SummarySource,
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
    JobDetails,
    Opportunity,
    OpportunitySource,
    OrganizationRef,
    Period,
    RegionRef,
)


@dataclass(frozen=True)
class MappingContext:
    """변환이 바깥에서 받아야 하는 값.

    "지금"을 함수 안에서 구하지 않는다 — 수집 시각과 기간 판정 기준일을 호출자가 넘기게 하면
    같은 원본이 항상 같은 결과를 내고, 넘기는 것을 빠뜨리면 그 자리에서 실패한다.
    """

    seen_at: datetime  # 이 원본을 본 시각
    today: date  # 기간 판정의 기준일(KST)


# ---------------------------------------------------------------------------
# 값 단위 변환 — 소스별 함수가 공유한다
# ---------------------------------------------------------------------------


def _text(value: object) -> str | None:
    """공백만 있는 값과 없는 값을 같게 취급해 `None`으로 접는다 — 빈 문자열을 저장하면
    "값이 있다"로 읽혀 조회 쪽에서 다시 걸러내야 한다."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _int(value: object) -> int | None:
    """천 단위 구분 기호가 섞인 원문 숫자를 정수로 바꾼다. 숫자가 없으면 `None`."""
    text = _text(value)
    if text is None:
        return None
    digits = re.sub(r"[^\d-]", "", text)
    if not digits or digits == "-":
        return None
    return int(digits)


def _iso_date(value: object) -> date | None:
    return parse_date_flexible(value)


def _content_hash(item: dict) -> str:
    """원본에 고유 ID가 없는 소스의 대체 식별자 — 제목과 상세 주소의 내용 해시."""
    seed = f"{item.get('title')}|{item.get('detail_url')}"
    return hashlib.sha1(seed.encode()).hexdigest()[:16]


def _native_id(item: dict, field: str) -> str:
    """그 사이트 안에서의 원본 ID. 필드가 비어 있으면 내용 해시로 대체한다 — 비어 있는 채로
    식별자를 만들면 서로 다른 항목이 같은 열쇠를 갖는다."""
    return _text(item.get(field)) or _content_hash(item)


def _organizations(*candidates: tuple[object, OrganizationRole]) -> list[OrganizationRef]:
    """(기관명, 역할) 쌍에서 이름이 있는 것만 남긴다. 역할이 다른 기관이 여럿일 수 있어 배열이다."""
    return [
        OrganizationRef(name=name, role=role)
        for name, role in ((_text(value), role) for value, role in candidates)
        if name is not None
    ]


def _regions(candidates: list[str] | None, region_type: RegionType) -> list[RegionRef]:
    """원문 지역 표기를 표준 코드로 바꾼다. 어느 표기에도 걸리지 않는 후보는 **버린다** —
    전국으로 넓히면 그 공고가 지역 필터 전체에 걸리고, 그 추측이 판정에 쓰인다."""
    texts = [text for text in candidates or [] if isinstance(text, str)]
    return [RegionRef(type=region_type, sido=code) for code in regions_in_texts(texts)]


def _one(value: object) -> list[str]:
    """지역 표기를 하나만 주는 소스를 목록 입력에 맞춘다 — 값이 없으면 빈 목록이다."""
    text = _text(value)
    return [text] if text is not None else []


def _joined(values: list[str] | None) -> str | None:
    """원문 목록을 줄바꿈으로 이어 하나의 서술로 만든다 — 항목 경계를 지우지 않기 위해 공백이
    아니라 줄바꿈으로 잇는다."""
    items = [text for text in (_text(value) for value in values or []) if text is not None]
    return "\n".join(items) or None


def _space_joined(*values: object) -> str | None:
    parts = [text for text in (_text(value) for value in values) if text is not None]
    return " ".join(parts) or None


def _raw_categories(*values: object) -> list[str]:
    """원본 사이트의 분류 문자열. 콤마로 여러 값을 담는 소스가 있어 쪼갠 뒤 중복을 없앤다 —
    우리 분야 어휘로 번역하지는 않는다(해석이 필요한 일이라 이 단계의 몫이 아니다)."""
    collected: list[str] = []
    for value in values:
        items = value if isinstance(value, list) else [value]
        for item in items:
            text = _text(item)
            if text is None:
                continue
            for piece in (part.strip() for part in text.split(",")):
                if piece and piece not in collected:
                    collected.append(piece)
    return collected


def _period(
    *,
    period_status: object,
    start: object,
    end: object,
    raw_text: object,
    activity_start: object = None,
    activity_end: object = None,
) -> Period:
    """기간 종류는 **날짜의 유무**로 정한다 — 사이트가 표시한 진행상태 문구는 갱신 시점이 달라
    실제 날짜와 어긋나는 경우가 있어 근거로 쓰지 않는다. 상시 모집만은 날짜로 표현할 수 없어
    원본의 상태값에서 받는다."""
    start_date = _iso_date(start)
    end_date = _iso_date(end)
    if _text(period_status) == "always_open":
        period_type = PeriodType.ALWAYS_OPEN
    elif start_date is not None or end_date is not None:
        period_type = PeriodType.FIXED
    else:
        period_type = PeriodType.UNSPECIFIED
    return Period(
        period_type=period_type,
        application_start_date=start_date,
        application_end_date=end_date,
        activity_start_date=_iso_date(activity_start),
        activity_end_date=_iso_date(activity_end),
        raw_period_text=_text(raw_text),
    )


def _age_eligibility(
    min_value: object, max_value: object
) -> tuple[AgeRestrictionType, int | None, int | None]:
    """지원대상 연령을 만 나이 범위로 옮긴다.

    `0~0`이나 `1~99`처럼 "제한 없음"을 뜻하는 관행 표기가 원본에 섞여 들어온다. 그 숫자를 실제
    제한으로 저장하면 판정이 틀리고, 반대로 "제한 없음"으로 단정하는 것도 추측이다 — 둘 다 하지
    않고 확인 불가로 남긴다.
    """
    low, high = _int(min_value), _int(max_value)
    unusable = (
        (not low and not high)
        or (low is not None and high is not None and low > high)
        or ((low or 0) <= 1 and (high or 0) >= 99)
    )
    if unusable:
        return AgeRestrictionType.UNKNOWN, None, None
    return AgeRestrictionType.RANGE, low or None, high or None


def _experience(text: object) -> tuple[ExperienceType | None, int | None]:
    """경력 조건 원문을 자격조건 축으로 옮긴다. 해석되지 않는 표기는 비워 둔다 —
    `UNKNOWN`으로 채우면 "확인했는데 모른다"와 "읽지 못했다"가 같아진다."""
    condition = (_text(text) or "").replace(" ", "")
    if not condition:
        return None, None
    if "무관" in condition:
        return ExperienceType.NONE, None
    years_match = re.search(r"(\d+)\s*년", condition)
    years = int(years_match.group(1)) if years_match else None
    entry, experienced = "신입" in condition, "경력" in condition
    if entry and experienced:
        return ExperienceType.ENTRY_OR_EXPERIENCED, years
    if entry:
        return ExperienceType.ENTRY, None
    if experienced:
        return ExperienceType.EXPERIENCED, years
    return None, None


_EMPLOYMENT_TYPE_ALIASES: tuple[tuple[str, EmploymentType], ...] = (
    ("정규직", EmploymentType.FULL_TIME),
    ("계약직", EmploymentType.CONTRACT),
    ("인턴", EmploymentType.INTERN),
    ("아르바이트", EmploymentType.PART_TIME),
    ("파트타임", EmploymentType.PART_TIME),
    ("시간제", EmploymentType.PART_TIME),
    ("프리랜서", EmploymentType.FREELANCE),
)


def _employment_types(text: object) -> list[EmploymentType]:
    """고용형태 원문을 어휘로 옮긴다. 걸리는 표기가 없으면 빈 목록이다 — `OTHER`로 밀어 넣으면
    "다른 형태였다"와 "읽지 못했다"가 구분되지 않는다."""
    condition = _text(text) or ""
    matched: list[EmploymentType] = []
    for alias, employment_type in _EMPLOYMENT_TYPE_ALIASES:
        if alias in condition and employment_type not in matched:
            matched.append(employment_type)
    return matched


def _documents(entries: object, *, name_key: str) -> list[DocumentRef]:
    """제출 서류·첨부 목록. 이름을 담는 키가 소스마다 다르므로 어느 키를 읽을지는 호출하는 쪽이
    정한다. 이름이 없는 항목은 무엇을 가리키는지 특정할 수 없어 버린다."""
    if not isinstance(entries, list):
        return []
    documents = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name = _text(entry.get(name_key))
        if name is None:
            continue
        documents.append(DocumentRef(name=name, url=_text(entry.get("url"))))
    return documents


def _build(
    *,
    context: MappingContext,
    source: str,
    native_id: str,
    legacy_category: str,
    title: str,
    period: Period,
    source_url: str | None = None,
    summary: str | None = None,
    summary_source: SummarySource | None = None,
    description: str | None = None,
    organizations: list[OrganizationRef] | None = None,
    raw_categories: list[str] | None = None,
    regions: list[RegionRef] | None = None,
    eligibility: Eligibility | None = None,
    eligibility_rules: EligibilityRuleSet | None = None,
    benefits: Benefits | None = None,
    application: Application | None = None,
    job_details: JobDetails | None = None,
    contact: Contact | None = None,
    view_count: int | None = None,
) -> Opportunity:
    """소스별 함수가 공유하는 조립 지점 — 넘기지 않은 값은 구조의 기본값으로 남는다.

    식별자는 `"<소스>:<원본 ID>"`다. 이 단계에서는 같은 공고가 여러 사이트에 있는지 알 수
    없으므로 서비스가 발급하는 대표 식별자를 만들 수 없고, 그것은 중복 판정 단계의 몫이다.
    재수집 때 같은 항목을 다시 찾는 열쇠로는 이 값이 그대로 쓰인다.

    공고 유형은 수집 시점에 소스 단위로 정해지는 분류값에서 옮긴다 — 같은 판단을 두 자리에서
    따로 하지 않기 위해, 그 분류값과 유형의 대응은 어휘 파일의 표 하나만 본다.
    """
    return Opportunity(
        opportunity_id=f"{source}:{native_id}",
        type=LEGACY_CATEGORY_TO_TYPE[legacy_category],
        title=title,
        period=period,
        sources=[
            OpportunitySource(
                source=source,
                source_native_id=native_id,
                source_url=source_url,
                last_seen_at=context.seen_at,
            )
        ],
        summary=summary,
        summary_source=summary_source if summary is not None else None,
        description=description,
        organizations=organizations or [],
        raw_categories=raw_categories or [],
        regions=regions or [],
        eligibility=eligibility if eligibility is not None else Eligibility(),
        eligibility_rules=eligibility_rules,
        benefits=benefits if benefits is not None else Benefits(),
        application=application if application is not None else Application(),
        job_details=job_details,
        contact=contact if contact is not None else Contact(),
        view_count=view_count,
    )


# ---------------------------------------------------------------------------
# 소스별 변환
# ---------------------------------------------------------------------------


def _central_government_regions(*texts: object) -> list[RegionRef]:
    """중앙부처 복지서비스의 지역. 이 목록에는 중앙부처가 전국을 대상으로 운영하는 서비스만 있다.
    특정 지역만 대상으로 하는 서비스는 이름이나 요약에 그 지역이 있으므로, 지역을 가리키는 표현이
    있으면 전국으로 적지 않고 비워 둔다."""
    text = " ".join(t for t in (_text(value) for value in texts) if t is not None)
    if normalize_regions([text]) or _LOCAL_AREA.search(text):
        return []
    return [RegionRef(type=RegionType.ELIGIBILITY, sido="NATIONWIDE")]


#: 시도 이름 없이 특정 지역을 가리키는 표현.
_LOCAL_AREA = re.compile(
    r"서해\s*5도|접경|폐광|댐\s*주변|발전소\s*주변|특별재난|도서민|도서\s*(?:지역|주민)|낙도|섬"
)


def _bokjiro(item: dict, title: str, context: MappingContext) -> Opportunity:
    return _build(
        context=context,
        source="bokjiro",
        native_id=_native_id(item, "service_id"),
        legacy_category="youth-policy",
        title=title,
        period=_period(
            period_status=item.get("period_status"),
            start=item.get("period_start"),
            end=item.get("period_end"),
            raw_text=item.get("raw_period_text"),
        ),
        source_url=_text(item.get("detail_url")),
        summary=_text(item.get("summary")),
        summary_source=SummarySource.SOURCE,
        description=_text(item.get("service_content")),
        organizations=_organizations((item.get("department"), OrganizationRole.SUPERVISING)),
        raw_categories=_raw_categories(
            item.get("life_cycle"), item.get("target_characteristic"), item.get("interest_theme")
        ),
        eligibility=Eligibility(
            additional_conditions=[
                text
                for text in (
                    _text(item.get("target_detail")),
                    _text(item.get("selection_criteria")),
                )
                if text is not None
            ]
        ),
        regions=_central_government_regions(title, item.get("summary")),
        benefits=Benefits(benefit_text=_text(item.get("service_content"))),
        application=Application(
            official_url=_text(item.get("detail_url")),
            documents=_documents(item.get("forms"), name_key="name"),
        ),
        contact=Contact(phone=_text(item.get("contact"))),
    )


#: 부서 이름만 있는 기관명("지역경제과"). 어느 기관의 부서인지 알 수 없어 상위 기관을 붙인다.
_DEPARTMENT_ONLY = re.compile(r"\S+(?:과|팀|담당관|정책관)")
_CITY = re.compile(r"\S+(?:시|군|구)")

#: 시도 기관 코드 → 이름. 등록기관의 상위 기관 이름이 비어 있고 코드만 있는 정책에 쓴다.
_PROVINCE_ORGS = {
    "5690000": "세종특별자치시",
    "6110000": "서울특별시",
    "6130000": "전남광주통합특별시",
    "6260000": "부산광역시",
    "6270000": "대구광역시",
    "6280000": "인천광역시",
    "6290000": "광주광역시",
    "6300000": "대전광역시",
    "6310000": "울산광역시",
    "6410000": "경기도",
    "6430000": "충청북도",
    "6440000": "충청남도",
    "6460000": "전라남도",
    "6470000": "경상북도",
    "6480000": "경상남도",
    "6500000": "제주특별자치도",
    "6530000": "강원특별자치도",
    "6540000": "전북특별자치도",
}


def _youth_organization(item: dict, field: str) -> str | None:
    """기관명. 부서 이름만 있으면 등록기관의 시군구나 시도를 앞에 붙인다."""
    name = _text(item.get(field))
    if name is None or not _DEPARTMENT_ONLY.fullmatch(name):
        return name
    unit = (_text(item.get("registrant_org")) or "").split()
    if len(unit) >= 2 and _CITY.fullmatch(unit[1]):
        return f"{unit[0]} {unit[1]} {name}"
    parent = _text(item.get("registrant_top_org")) or _PROVINCE_ORGS.get(
        _text(item.get("registrant_top_org_code")) or ""
    )
    return f"{parent} {name}" if parent else name


def _youth_income(item: dict) -> str | None:
    """소득 조건 서술. 금액 단위는 만원이다."""
    if "연소득" in youth_codes.restrictions("income_code", item.get("income_code")):
        low, high = _int(item.get("income_min")) or 0, _int(item.get("income_max")) or 0
        if high and low <= high:
            return (
                f"연소득 {low:,}만원 이상 {high:,}만원 이하" if low else f"연소득 {high:,}만원 이하"
            )
    text = _text(item.get("income_text"))
    return text if text and re.search(r"\w", text) else None


#: 추가 조건 서술이 나이를 다시 다루는 표현. 군 복무 기간만큼 상한을 늘리는 정책 등이 있어,
#: 이때는 나이 숫자만으로 부적격을 판정하지 않는다.
_AGE_EXCEPTION = re.compile(r"\d\s*세|나이|연령|병역|군\s*복무|의무\s*복무|제대")
#: 거주하지 않아도 되는 경우를 함께 적은 표현(관내 대학·직장, 부모 거주 등). 위와 같은 이유다.
_RESIDENCE_EXCEPTION = re.compile(r"소재|생활권|근무|재직|재학|직장|사업장|부모|또는|혹은")


def _youth_rules(
    item: dict, regions: list[str], min_age: int | None, max_age: int | None
) -> EligibilityRuleSet | None:
    """온통청년이 코드로 주는 자격 조건. 나이와 거주지역은 자동 판정 규칙으로, 나머지는 사람이
    확인할 조건으로 담는다 — 프로필이 쓰는 어휘와 코드표의 어휘가 달라 비교할 수 없다."""
    groups: list[EligibilityRuleGroup] = []
    checks: list[str] = []
    extra = _text(item.get("additional_qualification"))
    if min_age is not None or max_age is not None:
        low = f"{min_age}세 이상" if min_age is not None else ""
        high = f"{max_age}세 이하" if max_age is not None else ""
        evidence = " ".join(part for part in ("연령", low, high) if part)
        if extra and _AGE_EXCEPTION.search(extra):
            checks.append(evidence)
        else:
            groups.append(_rule_group("age", "BETWEEN", [min_age, max_age], evidence))
    if regions and "NATIONWIDE" not in regions:
        evidence = "거주지역 " + ", ".join(REGION_NAMES[code] for code in regions)
        if extra and _RESIDENCE_EXCEPTION.search(extra):
            checks.append(evidence)
        else:
            groups.append(_rule_group("region", "IN", regions, evidence))
    for label, field in (
        ("학력", "school_codes"),
        ("취업상태", "job_codes"),
        ("전공", "major_codes"),
        ("특화분야", "special_codes"),
        ("혼인상태", "marriage_code"),
    ):
        names = youth_codes.restrictions(field, item.get(field))
        if names:
            checks.append(f"{label}: {', '.join(names)}")
    income = _youth_income(item)
    if income:
        checks.append(f"소득: {income}")
    if extra:
        checks.append(extra)
    excluded = _text(item.get("excluded_target"))
    if excluded and re.search(r"\w", excluded):
        checks.append(f"참여 제한: {excluded}")
    return EligibilityRuleSet(groups=groups, manual_checks=checks) if groups or checks else None


def _rule_group(field: str, operator: str, value: list, evidence: str) -> EligibilityRuleGroup:
    return EligibilityRuleGroup(
        conditions=[
            EligibilityCondition(
                field_name=field, operator=operator, value=value, evidence=evidence
            )
        ]
    )


def _youthcenter(item: dict, title: str, context: MappingContext) -> Opportunity:
    restriction, min_age, max_age = _age_eligibility(
        item.get("target_min_age"), item.get("target_max_age")
    )
    regions = youth_codes.region_codes(item.get("region_codes"))
    # 상시 신청 정책의 날짜는 사업기간이다. 신청 마감일로 옮기면 없는 마감일이 생긴다.
    always = item.get("apply_period_code") == youth_codes.APPLY_PERIOD_ALWAYS
    return _build(
        context=context,
        source="youthcenter",
        native_id=_native_id(item, "policy_id"),
        legacy_category="youth-policy",
        title=title,
        period=_period(
            period_status="always_open" if always else item.get("period_status"),
            start=None if always else item.get("period_start"),
            end=None if always else item.get("period_end"),
            raw_text=item.get("raw_period_text"),
            activity_start=item.get("business_period_start"),
            activity_end=item.get("business_period_end"),
        ),
        source_url=_text(item.get("apply_url")) or _text(item.get("ref_url")),
        summary=_text(item.get("description")),
        summary_source=SummarySource.SOURCE,
        description=_text(item.get("support_content")),
        organizations=_organizations(
            (_youth_organization(item, "supervising_org"), OrganizationRole.SUPERVISING),
            (_youth_organization(item, "operating_org"), OrganizationRole.OPERATING),
        ),
        raw_categories=_raw_categories(
            item.get("keyword"), item.get("category_large"), item.get("category_medium")
        ),
        eligibility=Eligibility(
            age_restriction_type=restriction,
            min_age=min_age,
            max_age=max_age,
            additional_conditions=[
                text for text in (_text(item.get("additional_qualification")),) if text is not None
            ],
        ),
        eligibility_rules=_youth_rules(item, regions, min_age, max_age),
        regions=[RegionRef(type=RegionType.ELIGIBILITY, sido=code) for code in regions],
        benefits=Benefits(benefit_text=_text(item.get("support_content"))),
        application=Application(
            apply_url=_text(item.get("apply_url")),
            official_url=_text(item.get("ref_url")),
        ),
        view_count=_int(item.get("view_count")),
    )


def _linkareer(item: dict, title: str, context: MappingContext) -> Opportunity:
    return _build(
        context=context,
        source="linkareer",
        description=_text(item.get("detail_text")),
        native_id=_native_id(item, "activity_id"),
        legacy_category="contest",
        title=title,
        period=_period(
            period_status=item.get("period_status"),
            start=item.get("period_start"),
            end=item.get("period_end"),
            raw_text=item.get("raw_period_text"),
            activity_start=item.get("activity_start_at"),
            activity_end=item.get("activity_end_at"),
        ),
        source_url=_text(item.get("detail_url")),
        organizations=_organizations((item.get("organization"), OrganizationRole.HOST)),
        raw_categories=_raw_categories(item.get("categories")),
        regions=_regions(item.get("regions"), RegionType.ELIGIBILITY),
        eligibility=Eligibility(additional_conditions=_raw_categories(item.get("targets"))),
        benefits=Benefits(benefit_text=_joined(item.get("benefits"))),
        application=Application(official_url=_text(item.get("homepage_url"))),
        contact=Contact(
            person_name=_text(item.get("manager_name")),
            phone=_text(item.get("manager_phone")),
            email=_text(item.get("manager_email")),
        ),
        view_count=_int(item.get("view_count")),
    )


def _allcon(item: dict, title: str, context: MappingContext) -> Opportunity:
    return _build(
        context=context,
        source="allcon",
        description=_text(item.get("detail_text")),
        native_id=_native_id(item, "contest_id"),
        legacy_category="contest",
        title=title,
        period=_period(
            period_status=item.get("period_status"),
            start=item.get("period_start"),
            end=item.get("period_end"),
            raw_text=item.get("raw_period_text"),
        ),
        source_url=_text(item.get("detail_url")),
        organizations=_organizations(
            (item.get("host"), OrganizationRole.HOST),
            (item.get("organizer"), OrganizationRole.ORGANIZER),
            (item.get("sponsor"), OrganizationRole.SPONSOR),
        ),
        raw_categories=_raw_categories(item.get("category")),
        eligibility=Eligibility(
            additional_conditions=[
                text for text in (_text(item.get("target")),) if text is not None
            ]
        ),
        # 시상내역은 자유 서술이라 금액 자리를 채우지 않고 원문만 남긴다 — 텍스트에 여러 금액이
        # 섞여 있을 때 어느 것이 최고상이고 어느 것이 총액인지는 읽어야 알 수 있다.
        benefits=Benefits(benefit_text=_text(item.get("award"))),
        view_count=_int(item.get("view_count")),
    )


def _campuspick(item: dict, title: str, context: MappingContext) -> Opportunity:
    return _build(
        context=context,
        source="campuspick",
        native_id=_native_id(item, "contest_id"),
        legacy_category="contest",
        title=title,
        period=_period(
            period_status=item.get("period_status"),
            start=item.get("period_start"),
            end=item.get("period_end"),
            raw_text=item.get("raw_period_text"),
        ),
        source_url=_text(item.get("detail_url")),
        description=_text(item.get("detail_text")),
        organizations=_organizations((item.get("organization"), OrganizationRole.HOST)),
        # 이 소스만 최고상·총상금을 각각 따로 내려주므로 금액 자리를 채울 수 있다.
        # 0은 "정보 없음"의 관행 표기라 금액으로 저장하지 않는다.
        benefits=Benefits(
            top_prize_amount=_int(item.get("prize_top")) or None,
            total_prize_amount=_int(item.get("prize_total")) or None,
        ),
        application=Application(official_url=_text(item.get("homepage_url"))),
        view_count=_int(item.get("view_count")),
    )


def _data_go_kr(item: dict, title: str, context: MappingContext) -> Opportunity:
    return _build(
        context=context,
        source="data_go_kr",
        native_id=_content_hash(item),
        legacy_category="contest",
        title=title,
        period=_period(
            period_status=item.get("period_status"),
            start=item.get("period_start"),
            end=item.get("period_end"),
            raw_text=item.get("raw_period_text"),
        ),
        source_url=_text(item.get("detail_url")),
        organizations=_organizations((item.get("host"), OrganizationRole.HOST)),
        application=Application(official_url=_text(item.get("detail_url"))),
    )


def _linkareer_activity(item: dict, title: str, context: MappingContext) -> Opportunity:
    return _build(
        context=context,
        source="linkareer_activity",
        native_id=_native_id(item, "activity_id"),
        legacy_category="activity",
        title=title,
        description=_text(item.get("detail_text")),
        period=_period(
            period_status=item.get("period_status"),
            start=item.get("period_start"),
            end=item.get("period_end"),
            raw_text=item.get("raw_period_text"),
        ),
        source_url=_text(item.get("detail_url")),
        organizations=_organizations((item.get("organization"), OrganizationRole.HOST)),
        raw_categories=_raw_categories(item.get("sub_category"), item.get("categories")),
        regions=_regions(item.get("regions"), RegionType.ELIGIBILITY),
        eligibility=Eligibility(additional_conditions=_raw_categories(item.get("targets"))),
        benefits=Benefits(benefit_text=_joined(item.get("benefits"))),
        application=Application(official_url=_text(item.get("homepage_url"))),
        contact=Contact(
            person_name=_text(item.get("manager_name")),
            phone=_text(item.get("manager_phone")),
            email=_text(item.get("manager_email")),
        ),
        view_count=_int(item.get("view_count")),
    )


def _campuspick_activity(item: dict, title: str, context: MappingContext) -> Opportunity:
    return _build(
        context=context,
        source="campuspick_activity",
        native_id=_native_id(item, "activity_id"),
        legacy_category="activity",
        title=title,
        period=_period(
            period_status=item.get("period_status"),
            start=item.get("period_start"),
            end=item.get("period_end"),
            raw_text=item.get("raw_period_text"),
        ),
        source_url=_text(item.get("detail_url")),
        description=_text(item.get("detail_text")),
        organizations=_organizations((item.get("organization"), OrganizationRole.HOST)),
        application=Application(official_url=_text(item.get("homepage_url"))),
        view_count=_int(item.get("view_count")),
    )


def _allforyoung(item: dict, title: str, context: MappingContext) -> Opportunity:
    return _build(
        context=context,
        source="allforyoung",
        native_id=_native_id(item, "post_id"),
        legacy_category="activity",
        title=title,
        period=_period(
            period_status=item.get("period_status"),
            start=item.get("period_start"),
            end=item.get("period_end"),
            raw_text=item.get("raw_period_text"),
        ),
        source_url=_text(item.get("detail_url")),
        summary=_text(item.get("description")),
        summary_source=SummarySource.SOURCE,
        organizations=_organizations((item.get("organization"), OrganizationRole.HOST)),
        raw_categories=_raw_categories(item.get("tags")),
        application=Application(apply_url=_text(item.get("apply_url"))),
    )


def _applyhome(item: dict, title: str, context: MappingContext) -> Opportunity:
    return _build(
        context=context,
        source="applyhome",
        native_id=_native_id(item, "pblanc_no"),
        legacy_category="housing",
        title=title,
        period=_period(
            period_status=item.get("period_status"),
            start=item.get("period_start"),
            end=item.get("period_end"),
            raw_text=item.get("raw_period_text"),
        ),
        source_url=_text(item.get("detail_url")),
        # 목록에 요약이 없어 공고를 가리키는 값들로 한 줄을 만든다 — 사이트가 준 요약이 아니므로
        # 무엇이 만들었는지를 함께 남긴다.
        summary=_space_joined(item.get("region"), item.get("supply_type"), item.get("constructor")),
        summary_source=SummarySource.RULE,
        organizations=_organizations((item.get("constructor"), OrganizationRole.ORGANIZER)),
        raw_categories=_raw_categories(item.get("house_kind"), item.get("supply_type")),
        # 주택이 있는 곳이다 — 거주 요건인지는 원문에서 확인되지 않으므로 활동지로 둔다.
        regions=_regions(_one(item.get("region")), RegionType.ACTIVITY),
        contact=Contact(phone=_text(item.get("contact"))),
    )


_LH_NAME = "한국토지주택공사"


def _lh_apply(item: dict, title: str, context: MappingContext) -> Opportunity:
    return _build(
        context=context,
        source="lh_apply",
        native_id=_native_id(item, "pan_id"),
        legacy_category="housing",
        title=title,
        period=_period(
            period_status=item.get("period_status"),
            start=item.get("period_start"),
            end=item.get("period_end"),
            raw_text=item.get("raw_period_text"),
        ),
        source_url=_text(item.get("detail_url")),
        description=_text(item.get("detail_text")),
        # 한국토지주택공사의 청약 사이트라 모든 공고의 공급 주체가 같다.
        organizations=_organizations((_LH_NAME, OrganizationRole.SUPERVISING)),
        summary=_space_joined(item.get("region"), item.get("notice_type")),
        summary_source=SummarySource.RULE,
        raw_categories=_raw_categories(item.get("notice_board"), item.get("notice_type")),
        regions=_regions(_one(item.get("region")), RegionType.ACTIVITY),
        application=Application(
            documents=_documents(item.get("attachments"), name_key="file_name")
        ),
        view_count=_int(item.get("view_count")),
    )


def _job_period(item: dict, context: MappingContext) -> Period:
    """채용 달력 두 소스 전용 기간 판정. 이 둘은 수집 단계에서 기간을 판정하지 않고 시작일·
    마감일 원문만 남기므로 여기서 그 값으로 판정한다. 달력 응답에 "상시" 류 표기가 없어 상시
    모집 힌트는 넘기지 않는다."""
    judged = judge_period(
        start=item.get("start_date"), end=item.get("deadline"), today=context.today
    )
    return _period(
        period_status=judged["period_status"],
        start=judged["period_start"],
        end=judged["period_end"],
        raw_text=judged["raw_period_text"],
    )


def _job_details(item: dict) -> JobDetails:
    return JobDetails(
        employment_types=_employment_types(item.get("employment_type")),
        job_roles=[
            text for text in (_text(role) for role in item.get("job_category") or []) if text
        ],
    )


def _saramin(item: dict, title: str, context: MappingContext) -> Opportunity:
    experience_type, experience_years = _experience(item.get("experience"))
    return _build(
        context=context,
        source="saramin",
        native_id=_native_id(item, "source_job_id"),
        legacy_category="job",
        title=title,
        period=_job_period(item, context),
        source_url=_text(item.get("detail_url")),
        organizations=_organizations((item.get("company"), OrganizationRole.EMPLOYER)),
        regions=_regions(_one(item.get("location")), RegionType.WORK),
        eligibility=Eligibility(
            experience_type=experience_type, min_experience_years=experience_years
        ),
        job_details=_job_details(item),
        # 기업 자체 주소는 집계 사이트 주소(`source_url`)와 **다른 자리**에 둔다. 한 자리에
        # 섞으면 읽는 쪽이 기업 공고와 집계 페이지를 가릴 수 없다. 없으면 비운다 — 집계
        # 주소로 메우지 않는다.
        application=Application(
            official_url=_text(item.get("homepage_url")),
            apply_url=_text(item.get("application_url")),
        ),
    )


def _jobkorea(item: dict, title: str, context: MappingContext) -> Opportunity:
    experience_type, experience_years = _experience(item.get("experience"))
    return _build(
        context=context,
        source="jobkorea",
        native_id=_native_id(item, "source_job_id"),
        legacy_category="job",
        title=title,
        description=_text(item.get("detail_text")),
        period=_job_period(item, context),
        source_url=_text(item.get("detail_url")),
        application=Application(apply_url=_text(item.get("application_url"))),
        organizations=_organizations((item.get("company"), OrganizationRole.EMPLOYER)),
        regions=_regions(_one(item.get("location")), RegionType.WORK),
        eligibility=Eligibility(
            experience_type=experience_type, min_experience_years=experience_years
        ),
        job_details=_job_details(item),
    )


#: 소스 이름 → 그 소스의 canonical 변환 함수. 소스를 더하면 여기와 옆 파일의 표를 함께 고친다.
CANONICAL_MAPPERS: dict[str, Callable[[dict, str, MappingContext], Opportunity]] = {
    "bokjiro": _bokjiro,
    "youthcenter": _youthcenter,
    "linkareer": _linkareer,
    "allcon": _allcon,
    "campuspick": _campuspick,
    "data_go_kr": _data_go_kr,
    "linkareer_activity": _linkareer_activity,
    "campuspick_activity": _campuspick_activity,
    "allforyoung": _allforyoung,
    "saramin": _saramin,
    "jobkorea": _jobkorea,
    "applyhome": _applyhome,
    "lh_apply": _lh_apply,
}


def to_opportunity(source: str, item: dict, *, context: MappingContext) -> Opportunity | None:
    """원본 아이템 하나를 canonical 구조로 바꾼다. 변환할 수 없으면 `None`.

    `None`이 되는 경우는 둘이다 — 등록되지 않은 소스이거나, 제목이 비어 있는 항목이다. 제목이
    없으면 그것이 무엇에 대한 공고인지 가리킬 수 없고, 빈 제목으로 만들어 두면 "제목이 반드시
    있다"는 구조의 약속이 조용히 깨진다.
    """
    mapper = CANONICAL_MAPPERS.get(source)
    if mapper is None:
        return None
    title = _text(item.get("title"))
    if title is None:
        return None
    return mapper(item, title, context)
