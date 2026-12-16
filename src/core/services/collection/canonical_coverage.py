"""
출처별 canonical 필드 커버리지 — **어떤 출처가 어떤 필드를 채우는가**의 단일 출처.

역할/범위: 등록된 소스마다 규칙 변환이 채울 수 있는 canonical 필드 경로를 선언하고, 아무 출처도
채울 수 없는 경로에는 **그 이유**를 붙인다. 변환 코드(`canonical_mapping.py`)는 이 표를 읽지
않는다 — 읽으면 "표와 변환이 일치한다"는 검증이 동어반복이 되기 때문이다. 둘의 일치는
`tests/unit/test_canonical_mapping.py`가 양방향으로 강제한다.

## 왜 산문이 아니라 코드인가

"이 출처는 금액을 못 채운다"가 문서 문장으로만 있으면, 변환이 바뀌어도 문장은 그대로 남아
읽는 사람을 오도한다. 표를 코드로 두면 변환이 선언을 벗어나는 순간 테스트가 실패한다.

## 이 표가 막는 것

| 상황 | 무엇이 실패하는가 |
|---|---|
| 선언에 없는 필드를 변환이 채운다 | 그 출처의 행과 실제 결과가 어긋난다 |
| 선언이 주장하는 필드를 변환이 못 채운다 | 같은 비교의 반대 방향 |
| 구조에 필드를 더하고 아무 데도 적지 않는다 | 모든 경로가 "누가 채우거나 왜 못 채우는지" 중 하나를 가져야 한다 |
| 한 출처를 고치다 다른 출처의 결과가 바뀐다 | 고치지 않은 출처의 행이 어긋난다 |

## "못 채운다"를 네 갈래로 나누는 이유

"비어 있다"만 적으면 빠뜨린 것과 수단이 없는 것이 섞인다. 수단이 생겼을 때 무엇을 다시
볼지 알 수 있어야 하므로 사유를 네 종류로 가른다(`Blocker`).

## 경로 표기

`eligibility.min_age`처럼 점으로 잇는다. 배열 안의 값은 몇 번째인지를 적지 않는다
(`organizations.name`) — 몇 번째 항목이 채워지는지는 원본마다 다르고, 계약으로 고정할 것은
"그 자리를 채울 수 있는가"이기 때문이다.
"""

from __future__ import annotations

from dataclasses import MISSING, Field, fields, is_dataclass
from enum import StrEnum
from typing import get_args, get_origin

from src.core.types.opportunity.models import Opportunity


class Blocker(StrEnum):
    """어느 출처도 그 필드를 채우지 못하는 이유."""

    ABSENT_AT_EVERY_ORIGIN = "ABSENT_AT_EVERY_ORIGIN"  # 등록된 어느 사이트도 그 값을 싣지 않는다
    NEEDS_AI = "NEEDS_AI"  # 원문은 있으나 해석이 필요하다 — 규칙으로 확정할 수 없다
    NEEDS_LATER_STAGE = "NEEDS_LATER_STAGE"  # 수집 시점에는 아직 알 수 없다(저장·중복판정·품질)
    FIXED_BY_DEFAULT = "FIXED_BY_DEFAULT"  # 구조의 기본값이 이미 정답이라 변환이 손대지 않는다


#: 아무 출처도 채우지 못하는 경로 → (사유, 설명).
#:
#: 키는 경로 **또는 그 상위 경로**다 — 상위 경로를 적으면 그 아래 전부를 덮는다(판정 규칙
#: 트리처럼 잎이 여럿인 묶음을 한 줄로 적기 위함이다).
BLOCKED: dict[str, tuple[Blocker, str]] = {
    "categories": (
        Blocker.NEEDS_AI,
        "분야는 제목·본문을 읽어야 정해진다. 원본 사이트의 분류 문자열은 어휘가 달라 그대로 쓸 수 "
        "없고, 번역하는 대신 raw_categories에 원문으로 보존한다",
    ),
    "target_groups": (
        Blocker.NEEDS_AI,
        "응모대상 원문은 '국내 대학(원)생 및 일반인'처럼 한 문장에 여러 대상과 예외가 섞여 있어 "
        "어휘 하나로 접을 수 없다. 원문은 eligibility.additional_conditions에 남는다",
    ),
    "activity_mode": (
        Blocker.NEEDS_AI,
        "온라인인지 오프라인인지를 명시하는 필드를 가진 사이트가 없다 — 본문을 읽어야 안다",
    ),
    "eligibility.education_levels": (
        Blocker.NEEDS_AI,
        "학력 조건은 자격 서술 문장 안에 있어 읽어야 뽑힌다",
    ),
    "eligibility.employment_statuses": (
        Blocker.NEEDS_AI,
        "취업 상태 조건도 자격 서술 문장 안에 있다",
    ),
    "eligibility.income_condition": (
        Blocker.NEEDS_AI,
        "소득 요건은 '기준중위소득 150% 이하'처럼 서술로만 있고 비율을 숫자로 내려주는 사이트가 없다",
    ),
    "eligibility_rules.groups.conditions.negate": (
        Blocker.FIXED_BY_DEFAULT,
        "코드로 오는 자격 조건은 모두 허용 조건이다. 제외 조건은 서술로만 있어 확인할 조건에 담는다",
    ),
    "benefits.benefit_types": (
        Blocker.NEEDS_AI,
        "혜택 종류는 시상·지원 내역 서술을 읽어야 가려진다. 원문은 benefits.benefit_text에 남는다",
    ),
    "application.apply_method": (
        Blocker.NEEDS_AI,
        "신청 방법을 설명 문장으로 주는 사이트는 있으나 어느 방식인지는 그 문장을 읽어야 안다",
    ),
    "regions.sigungu": (
        Blocker.NEEDS_AI,
        "사이트가 주는 지역 표기는 시도 단위다. 시군구는 본문에서 뽑아야 하고 행정구역 개편으로 "
        "바뀌므로 고정 목록으로 맞출 수도 없다",
    ),
    "evidence": (
        Blocker.NEEDS_AI,
        "근거 문장은 값을 뽑은 주체가 그 자리에서 함께 남기는 것이다 — 규칙 변환은 필드를 옮기기만 "
        "하므로 인용할 문장을 고르지 않는다",
    ),
    "embedding": (
        Blocker.NEEDS_AI,
        "의미 검색용 벡터는 생성에 건당 비용이 든다",
    ),
    "contact.department": (
        Blocker.ABSENT_AT_EVERY_ORIGIN,
        "문의 담당 부서를 따로 싣는 사이트가 없다. 연락처는 전화번호·담당자 단위로만 제공된다",
    ),
    "job_details.salary_min": (
        Blocker.ABSENT_AT_EVERY_ORIGIN,
        "채용 두 소스는 달력 응답에서 급여를 내려주지 않는다",
    ),
    "job_details.salary_max": (
        Blocker.ABSENT_AT_EVERY_ORIGIN,
        "상한도 같다 — 급여 범위를 내려주는 채용 소스가 없다",
    ),
    "job_details.salary_type": (
        Blocker.ABSENT_AT_EVERY_ORIGIN,
        "급여 자체가 원본에 없으므로 연봉·월급 같은 지급 단위도 올 자리가 없다",
    ),
    "quality": (
        Blocker.NEEDS_LATER_STAGE,
        "공개 가능 여부와 그 사유는 추출 결과를 보고 판정한다 — 수집 시점에는 판정할 대상이 없다",
    ),
    "created_at": (
        Blocker.NEEDS_LATER_STAGE,
        "이 기회가 처음 만들어진 시각은 저장하는 쪽이 부여한다. 변환은 같은 원본에서 항상 같은 "
        "결과를 내야 하므로 시각을 스스로 찍지 않는다",
    ),
    "updated_at": (
        Blocker.NEEDS_LATER_STAGE,
        "'의미가 마지막으로 바뀐 시각'은 이전 값과 견줘야 알 수 있다 — 변환은 이전 값을 모른다",
    ),
    "refined_by_pipeline_version": (
        Blocker.NEEDS_LATER_STAGE,
        "정제를 돌린 쪽이 자기 버전을 적는다",
    ),
    "sources.raw_ref": (
        Blocker.NEEDS_LATER_STAGE,
        "원문 식별자에는 버전 번호가 들어가고, 그 번호는 원문을 저장하는 쪽이 부여한다",
    ),
    "sources.refined_from_content_hash": (
        Blocker.NEEDS_LATER_STAGE,
        "무엇을 보고 정제했는지는 정제한 쪽이 적는다",
    ),
    "sources.first_collected_at": (
        Blocker.NEEDS_LATER_STAGE,
        "처음 본 시각은 이미 저장된 값을 지켜야 하는 값이다 — 다시 볼 때마다 지금으로 덮으면 "
        "'처음'이 사라진다. 저장하는 쪽이 기존 값을 보존한다",
    ),
    "sources.deduplication_confidence": (
        Blocker.NEEDS_LATER_STAGE,
        "같은 공고로 묶을 때의 확신도이므로 중복 판정이 채운다",
    ),
    "benefits.currency": (
        Blocker.FIXED_BY_DEFAULT,
        "수집 대상이 전부 국내 공고라 통화는 구조의 기본값 그대로다",
    ),
    "regions.country": (
        Blocker.FIXED_BY_DEFAULT,
        "같은 이유로 국가 코드도 기본값 그대로다",
    ),
    "schema_version": (
        Blocker.FIXED_BY_DEFAULT,
        "현재 구조 번호는 구조 파일이 들고 있고 변환이 고를 값이 아니다",
    ),
    "processing_version": (
        Blocker.FIXED_BY_DEFAULT,
        "처리 버전도 같다 — 올리는 사람이 상수를 올린다",
    ),
}


#: 소스 → 그 소스의 규칙 변환이 채우는 canonical 필드 경로.
#:
#: 여기 **없는** 경로의 사유는 둘 중 하나다 — `BLOCKED`에 적힌 사유이거나, 다른 출처는 채우지만
#: 이 사이트가 그 값을 싣지 않는 경우다(후자는 `missing_at_origin()`이 계산한다).
COVERAGE: dict[str, frozenset[str]] = {
    "bokjiro": frozenset(
        {
            "application.documents.name",
            "application.documents.url",
            "application.official_url",
            "benefits.benefit_text",
            "contact.phone",
            "description",
            "eligibility.additional_conditions",
            "opportunity_id",
            "organizations.name",
            "organizations.role",
            "period.application_end_date",
            "period.application_start_date",
            "period.period_type",
            "period.raw_period_text",
            "raw_categories",
            "regions.sido",
            "regions.type",
            "sources.last_seen_at",
            "sources.source",
            "sources.source_native_id",
            "sources.source_url",
            "summary",
            "summary_source",
            "title",
            "type",
        }
    ),
    "youthcenter": frozenset(
        {
            "application.apply_url",
            "application.official_url",
            "benefits.benefit_text",
            "description",
            "eligibility.additional_conditions",
            "eligibility.age_restriction_type",
            "eligibility.max_age",
            "eligibility.min_age",
            "eligibility_rules.groups.conditions.evidence",
            "eligibility_rules.groups.conditions.field_name",
            "eligibility_rules.groups.conditions.operator",
            "eligibility_rules.groups.conditions.value",
            "eligibility_rules.manual_checks",
            "opportunity_id",
            "organizations.name",
            "organizations.role",
            "period.activity_end_date",
            "period.activity_start_date",
            "period.application_end_date",
            "period.application_start_date",
            "period.period_type",
            "period.raw_period_text",
            "raw_categories",
            "regions.sido",
            "regions.type",
            "sources.last_seen_at",
            "sources.source",
            "sources.source_native_id",
            "sources.source_url",
            "summary",
            "summary_source",
            "title",
            "type",
            "view_count",
        }
    ),
    "linkareer": frozenset(
        {
            "description",
            "application.official_url",
            "benefits.benefit_text",
            "contact.email",
            "contact.person_name",
            "contact.phone",
            "eligibility.additional_conditions",
            "opportunity_id",
            "organizations.name",
            "organizations.role",
            "period.activity_end_date",
            "period.activity_start_date",
            "period.application_end_date",
            "period.application_start_date",
            "period.period_type",
            "period.raw_period_text",
            "raw_categories",
            "regions.sido",
            "regions.type",
            "sources.last_seen_at",
            "sources.source",
            "sources.source_native_id",
            "sources.source_url",
            "title",
            "type",
            "view_count",
        }
    ),
    "allcon": frozenset(
        {
            "description",
            "benefits.benefit_text",
            "eligibility.additional_conditions",
            "opportunity_id",
            "organizations.name",
            "organizations.role",
            "period.application_end_date",
            "period.application_start_date",
            "period.period_type",
            "period.raw_period_text",
            "raw_categories",
            "sources.last_seen_at",
            "sources.source",
            "sources.source_native_id",
            "sources.source_url",
            "title",
            "type",
            "view_count",
        }
    ),
    "campuspick": frozenset(
        {
            "application.official_url",
            "benefits.top_prize_amount",
            "benefits.total_prize_amount",
            "description",
            "opportunity_id",
            "organizations.name",
            "organizations.role",
            "period.application_end_date",
            "period.application_start_date",
            "period.period_type",
            "period.raw_period_text",
            "sources.last_seen_at",
            "sources.source",
            "sources.source_native_id",
            "sources.source_url",
            "title",
            "type",
            "view_count",
        }
    ),
    "data_go_kr": frozenset(
        {
            "application.official_url",
            "opportunity_id",
            "organizations.name",
            "organizations.role",
            "period.application_end_date",
            "period.application_start_date",
            "period.period_type",
            "period.raw_period_text",
            "sources.last_seen_at",
            "sources.source",
            "sources.source_native_id",
            "sources.source_url",
            "title",
            "type",
        }
    ),
    "linkareer_activity": frozenset(
        {
            "description",
            "application.official_url",
            "benefits.benefit_text",
            "contact.email",
            "contact.person_name",
            "contact.phone",
            "eligibility.additional_conditions",
            "opportunity_id",
            "organizations.name",
            "organizations.role",
            "period.application_end_date",
            "period.application_start_date",
            "period.period_type",
            "period.raw_period_text",
            "raw_categories",
            "regions.sido",
            "regions.type",
            "sources.last_seen_at",
            "sources.source",
            "sources.source_native_id",
            "sources.source_url",
            "title",
            "type",
            "view_count",
        }
    ),
    "campuspick_activity": frozenset(
        {
            "application.official_url",
            "description",
            "opportunity_id",
            "organizations.name",
            "organizations.role",
            "period.application_end_date",
            "period.application_start_date",
            "period.period_type",
            "period.raw_period_text",
            "sources.last_seen_at",
            "sources.source",
            "sources.source_native_id",
            "sources.source_url",
            "title",
            "type",
            "view_count",
        }
    ),
    "allforyoung": frozenset(
        {
            "application.apply_url",
            "opportunity_id",
            "organizations.name",
            "organizations.role",
            "period.application_end_date",
            "period.application_start_date",
            "period.period_type",
            "period.raw_period_text",
            "raw_categories",
            "sources.last_seen_at",
            "sources.source",
            "sources.source_native_id",
            "sources.source_url",
            "summary",
            "summary_source",
            "title",
            "type",
        }
    ),
    "saramin": frozenset(
        {
            "application.apply_url",
            "application.official_url",
            "eligibility.experience_type",
            "opportunity_id",
            "organizations.name",
            "organizations.role",
            "period.application_end_date",
            "period.application_start_date",
            "period.period_type",
            "regions.sido",
            "regions.type",
            "sources.last_seen_at",
            "sources.source",
            "sources.source_native_id",
            "sources.source_url",
            "title",
            "type",
        }
    ),
    "jobkorea": frozenset(
        {
            "description",
            "application.apply_url",
            "eligibility.experience_type",
            "eligibility.min_experience_years",
            "job_details.employment_types",
            "job_details.job_roles",
            "opportunity_id",
            "organizations.name",
            "organizations.role",
            "period.application_end_date",
            "period.application_start_date",
            "period.period_type",
            "regions.sido",
            "regions.type",
            "sources.last_seen_at",
            "sources.source",
            "sources.source_native_id",
            "sources.source_url",
            "title",
            "type",
        }
    ),
    "applyhome": frozenset(
        {
            "contact.phone",
            "opportunity_id",
            "organizations.name",
            "organizations.role",
            "period.application_end_date",
            "period.application_start_date",
            "period.period_type",
            "period.raw_period_text",
            "raw_categories",
            "regions.sido",
            "regions.type",
            "sources.last_seen_at",
            "sources.source",
            "sources.source_native_id",
            "sources.source_url",
            "summary",
            "summary_source",
            "title",
            "type",
        }
    ),
    "lh_apply": frozenset(
        {
            "application.documents.name",
            "application.documents.url",
            "opportunity_id",
            "organizations.name",
            "organizations.role",
            "period.application_end_date",
            "period.application_start_date",
            "period.period_type",
            "period.raw_period_text",
            "raw_categories",
            "regions.sido",
            "regions.type",
            "sources.last_seen_at",
            "sources.source",
            "sources.source_native_id",
            "sources.source_url",
            "summary",
            "summary_source",
            "title",
            "type",
            "view_count",
        }
    ),
}

#: 소스 → 그 행을 읽는 사람이 알아야 할 것. 행이 유독 얇거나 두꺼운 이유를 적는다.
COVERAGE_NOTES: dict[str, str] = {
    "bokjiro": (
        "소관부처만 기관으로 싣는다. 중앙부처 서비스 목록이라 특정 지역 표현이 없으면 전국으로 "
        "본다. 지원대상·선정기준은 서술이라 자격조건 원문으로만 들어가고, "
        "신청방법 설명은 담을 자리가 없다"
    ),
    "youthcenter": (
        "지원 연령과 거주지역을 숫자·코드로 내려주는 유일한 출처라 자동 판정 규칙까지 채운다. "
        "학력·취업상태 같은 나머지 코드는 사람이 확인할 조건으로 담는다"
    ),
    "linkareer": (
        "활동 기간을 접수 기간과 따로 내려주는 유일한 출처이고, 담당자 연락처도 여기에만 있다"
    ),
    "allcon": (
        "주최·주관·후원 세 역할이 각각 따로 오는 유일한 출처다. 시상내역은 자유 서술이라 금액 자리는 비운다"
    ),
    "campuspick": (
        "최고상·총상금을 숫자로 분리해 주는 유일한 출처라 금액 자리를 채운다. 분야 문자열은 주지 않는다"
    ),
    "data_go_kr": (
        "목록 카드만 있고 상세는 기관별 사이트로 흩어져 일반 파서로 열 수 없다 — 가장 얇은 행이다"
    ),
    "linkareer_activity": ("공모전 쪽과 같은 구조지만 활동 기간이 없다 — 접수 기간만 온다"),
    "campuspick_activity": (
        "공모전 쪽과 같은 구조에서 상금만 빠진다 — 대외활동에는 상금 표기가 없다"
    ),
    "allforyoung": (
        "사이트가 본문을 이미 요약해 주므로 그 요약을 그대로 싣는다. 기관명 밖의 상세 필드는 없다"
    ),
    "saramin": (
        "달력 응답이 고용형태와 직무 분류를 주지 않아 채용 상세가 비고, 경력 표기만 자격조건으로 간다. "
        "채용 두 소스 중 기업 자체 주소가 오는 쪽이다 — 상세 페이지를 한 번 더 받아 얻는다"
    ),
    "jobkorea": (
        "채용 두 소스 중 고용형태·직무 분류가 실제로 오는 쪽이다 — 같은 도메인이라도 행이 다르다"
    ),
    "applyhome": ("출처 상세 주소는 공고번호로 만든다. 자격조건은 첨부 공고문에만 있어 비어 있다"),
    "lh_apply": (
        "한국토지주택공사의 사이트라 기관이 모든 공고에서 같다. 첨부 공고문은 주소만 보존한다"
    ),
}


def _dataclass_in(annotation: object) -> type | None:
    """애너테이션이 가리키는 dataclass — `list[X]`와 `X | None` 안쪽까지 들여다본다."""
    candidates: list[object] = [annotation]
    if get_origin(annotation) is not None:
        candidates = list(get_args(annotation))
    for candidate in candidates:
        if isinstance(candidate, type) and is_dataclass(candidate):
            return candidate
    return None


def canonical_field_paths() -> frozenset[str]:
    """canonical 구조의 모든 잎 경로. 배열 안의 dataclass도 같은 점 표기로 들어간다."""
    return frozenset(_paths(Opportunity))


def _paths(cls: type, prefix: str = "") -> list[str]:
    collected: list[str] = []
    for declared in fields(cls):
        path = f"{prefix}{declared.name}"
        nested = _dataclass_in(declared.type)
        if nested is not None and nested is not cls:
            collected.extend(_paths(nested, f"{path}."))
        else:
            collected.append(path)
    return collected


def _is_filled(value: object, declared: Field) -> bool:
    """그 자리가 **채워졌는가** — 비어 있는 값과 구조의 기본값은 채운 것으로 보지 않는다.

    기본값을 제외하는 이유: `activity_mode`의 `UNKNOWN`이나 `publish_status`의 `PUBLISHED`처럼
    "아직 모른다/따로 정하지 않았다"를 뜻하는 기본값을 채움으로 세면, 아무것도 알아내지 못한
    변환이 그 필드를 채웠다고 주장하게 된다.
    """
    if value is None:
        return False
    if isinstance(value, (list, str, dict, tuple)) and len(value) == 0:
        return False
    if declared.default is not MISSING and value == declared.default:
        return False
    if declared.default_factory is not MISSING and value == declared.default_factory():
        return False
    return True


def filled_field_paths(opportunity: object) -> frozenset[str]:
    """변환 결과가 실제로 채운 경로. 배열은 **항목 중 하나라도** 채웠으면 채운 것으로 본다."""
    return frozenset(_filled(opportunity))


def _filled(instance: object, prefix: str = "") -> set[str]:
    collected: set[str] = set()
    for declared in fields(instance):  # type: ignore[arg-type]
        value = getattr(instance, declared.name)
        path = f"{prefix}{declared.name}"
        nested = _dataclass_in(declared.type)
        if nested is None or nested is type(instance):
            if _is_filled(value, declared):
                collected.add(path)
            continue
        if isinstance(value, list):
            for element in value:
                collected |= _filled(element, f"{path}.")
        elif value is not None:
            collected |= _filled(value, f"{path}.")
    return collected


def blocker_of(path: str) -> tuple[Blocker, str] | None:
    """그 경로(또는 그것을 덮는 상위 경로)에 적힌 사유 — 없으면 `None`."""
    parts = path.split(".")
    for depth in range(len(parts), 0, -1):
        entry = BLOCKED.get(".".join(parts[:depth]))
        if entry is not None:
            return entry
    return None


def fillable_paths() -> frozenset[str]:
    """어느 한 출처라도 채울 수 있는 경로 전체."""
    return frozenset().union(*COVERAGE.values()) if COVERAGE else frozenset()


def missing_at_origin(source: str) -> frozenset[str]:
    """다른 출처는 채우는데 이 사이트는 그 값을 싣지 않아 비는 경로."""
    return fillable_paths() - COVERAGE[source]
