"""
도메인 구조 ↔ 관계형 저장 모델의 **대응 계약** 테스트.

## 왜 이 파일이 있는가

도메인 구조에 필드를 하나 더하고 저장 모델에 빠뜨려도, 또 그 반대로 저장 칼럼만 지워도, 다른
검사는 **하나도 실패하지 않는다.** `test_postgres_schema.py`는 테이블이 통째로 사라지는 것만 잡고
칼럼 단위는 양방향 모두 보지 않기 때문이다. 그 상태로는 "필드를 더했는데 저장이 안 되는" 일이
접속 문자열을 넣은 날에야 드러난다.

옛 구조에는 같은 역할을 하는 `test_common_activity_dto.py`가 있었다. 새 구조가 옛 구조보다 약한
방어를 갖지 않게 하는 것이 이 파일의 목적이다.

## 무엇을 견주는가

도메인 구조를 재귀로 훑어 **잎 필드의 경로**를 모으고(`Opportunity.eligibility.min_age` 같은
점 표기), 그것이 저장 쪽 어딘가에 자리를 갖는지 확인한다. 자리는 셋 중 하나다.

1. 같은 이름의 **칼럼**
2. 그 값만 담는 **자식 테이블**(거르는 값이라 행으로 뺀 것)
3. **JSON 칼럼**(거르지 않는 자유 문자열이라 뭉쳐 둔 것)

3번은 이름만으로 판정할 수 없으므로 `_STORED_AS_JSON`에 **이유와 함께** 손으로 적는다. 목록에
적는 행위 자체가 "이 값은 행으로 거르지 않기로 했다"는 결정의 기록이다 — 새 필드를 추가한 사람은
칼럼을 만들거나, 자식 테이블을 만들거나, 이 목록에 이유를 적어야 한다. 셋 다 하지 않으면 실패한다.
"""

from dataclasses import MISSING, is_dataclass
from dataclasses import fields as dataclass_fields
from typing import get_args, get_origin

import pytest

from src.core.types.opportunity import models as domain
from src.infra.postgres.opportunity_tables import Base

# 저장은 되지만 자기 칼럼을 갖지 않는 값 — 경로 → 어디에 어떻게 담기는가.
# "거르는 값은 행으로, 거르지 않는 자유 문자열은 JSON으로"라는 기준의 적용 기록이다.
_STORED_AS_JSON: dict[str, str] = {
    "raw_categories": "원본 분류 문자열 — 되짚을 근거이지 거르는 값이 아니다(opportunities.raw_categories)",
    "quality.quality_issues": "공개를 막은 사유 코드 — 보여주는 값이다(opportunities.quality_issues)",
    "eligibility.additional_conditions": "규격화 불가 조건의 원문 — 거르지 않는다",
    "eligibility.income_condition.median_income_ratio_max": (
        "소득 요건 — opportunity_eligibility.income_median_ratio_max로 평탄화"
    ),
    "eligibility.income_condition.description": (
        "소득 요건 — opportunity_eligibility.income_description으로 평탄화"
    ),
    "eligibility_rules.groups": "판정 규칙 트리 — 재귀 구조라 관계로 펴면 조회가 어려워진다(rules JSONB)",
    "eligibility_rules.manual_checks": "자동 판정 불가 조건의 원문 — 같은 rules JSONB에 담긴다",
    "job_details.job_roles": "직무명 — 표준 목록으로 고정하기엔 너무 다양하다",
    "contact.department": "문의처 — opportunities.contact_* 칼럼으로 평탄화(1:1에 칼럼 넷)",
    "contact.person_name": "문의처 — opportunities.contact_person_name 칼럼으로 평탄화",
    "contact.phone": "문의처 — opportunities.contact_phone 칼럼으로 평탄화",
    "contact.email": "문의처 — opportunities.contact_email 칼럼으로 평탄화",
    "benefits.benefit_text": "혜택 — opportunity_benefits 테이블로 나간다",
    "benefits.top_prize_amount": "혜택 — opportunity_benefits.top_prize_amount 칼럼",
    "benefits.total_prize_amount": "혜택 — opportunity_benefits.total_prize_amount 칼럼",
    "benefits.currency": "혜택 — opportunity_benefits.currency 칼럼",
    "benefits.benefit_types": "혜택 종류 — opportunity_benefit_types 자식 테이블",
    "eligibility.age_restriction_type": "자격 — opportunity_eligibility 테이블로 나간다",
    "eligibility.min_age": "자격 — opportunity_eligibility.min_age 칼럼",
    "eligibility.max_age": "자격 — opportunity_eligibility.max_age 칼럼",
    "eligibility.experience_type": "자격 — opportunity_eligibility.experience_type 칼럼(DB ENUM)",
    "eligibility.min_experience_years": "자격 — opportunity_eligibility.min_experience_years 칼럼",
    "eligibility.education_levels": "자격 — opportunity_education_levels 자식 테이블",
    "eligibility.employment_statuses": "자격 — opportunity_employment_statuses 자식 테이블",
    "job_details.salary_min": "채용 상세 — opportunity_job_details 테이블로 나간다",
    "job_details.salary_max": "채용 상세 — opportunity_job_details.salary_max 칼럼",
    "job_details.salary_type": "채용 상세 — opportunity_job_details.salary_type 칼럼",
    "job_details.employment_types": "채용 상세 — opportunity_employment_types 자식 테이블",
    "embedding": (
        "의미 검색용 벡터 — 생성에 건당 비용이 들어 아직 채우지 않는다. 채우기로 결정하면 "
        "전용 칼럼 타입이 필요하므로 그때 저장 모델에 더한다"
    ),
    # 아래 셋은 자식 테이블이 통째로 맡는다(항목마다 행이 하나씩).
    "organizations": "opportunity_organizations 테이블",
    "categories": "opportunity_categories 테이블",
    "target_groups": "opportunity_target_groups 테이블",
    "regions": "opportunity_regions 테이블",
    "sources": "opportunity_sources 테이블",
    "evidence": "opportunity_evidence 테이블",
    "application.documents": "opportunity_documents 테이블",
}


def _leaf_paths(cls: type, prefix: str = "") -> list[str]:
    """dataclass 트리를 훑어 잎 필드의 점 표기 경로를 모은다."""
    paths: list[str] = []
    for f in dataclass_fields(cls):
        path = f"{prefix}{f.name}"
        nested = _nested_dataclass(f.type)
        if nested is not None and nested is not cls:
            paths.extend(_leaf_paths(nested, f"{path}."))
        else:
            paths.append(path)
    return paths


def _nested_dataclass(annotation: object) -> type | None:
    """애너테이션이 중첩 dataclass 하나를 가리키면 그 클래스를 돌려준다.

    리스트는 따라가지 않는다 — 리스트는 자식 테이블이 통째로 맡는 단위라 잎으로 본다.
    """
    candidates = [annotation]
    origin = get_origin(annotation)
    if origin is not None:
        if origin is list:
            return None
        candidates = list(get_args(annotation))
    for candidate in candidates:
        if isinstance(candidate, type) and is_dataclass(candidate):
            return candidate
    return None


def _all_storage_column_names() -> set[str]:
    return {column.name for table in Base.metadata.sorted_tables for column in table.columns}


def test_every_domain_field_has_a_place_in_storage():
    """도메인에 필드를 더하고 저장 모델에 빠뜨리면 여기서 실패한다.

    실패했다면 셋 중 하나를 하면 된다 — 칼럼을 만들거나, 자식 테이블을 만들거나,
    `_STORED_AS_JSON`에 "왜 자기 칼럼이 없어도 되는지"를 적는 것.
    """
    columns = _all_storage_column_names()
    missing = []
    for path in _leaf_paths(domain.Opportunity):
        if path in _STORED_AS_JSON:
            continue
        leaf = path.rsplit(".", 1)[-1]
        # 최상위 식별자는 저장 쪽에서 기본키 이름(`id`)을 쓴다.
        if path == "opportunity_id" and "id" in columns:
            continue
        if leaf not in columns:
            missing.append(path)

    assert missing == [], (
        f"저장할 자리가 없는 도메인 필드: {missing} — "
        "src/infra/postgres/opportunity_tables.py에 칼럼이나 자식 테이블을 만들거나, "
        "이 파일의 _STORED_AS_JSON에 이유를 적을 것"
    )


def test_json_allowlist_has_no_stale_entries():
    """구조에서 사라진 필드가 목록에 남아 있으면 그것도 드리프트다 — 목록이 결정의 기록이므로
    없는 필드에 대한 결정이 남아 있으면 읽는 사람을 오도한다."""
    known = set(_leaf_paths(domain.Opportunity))
    stale = set(_STORED_AS_JSON) - known
    assert stale == set(), f"구조에 없는 경로가 _STORED_AS_JSON에 남아 있다: {sorted(stale)}"


def test_every_json_allowlist_entry_states_a_reason():
    """이유 없이 목록에 적는 것만으로 검사를 통과하면, 이 목록은 규칙이 아니라 도피처가 된다."""
    for path, reason in _STORED_AS_JSON.items():
        assert len(reason) >= 15, f"{path}: 이유가 너무 짧다 — 왜 자기 칼럼이 없어도 되는지 적을 것"


def test_enum_typed_domain_fields_are_enum_typed_in_storage():
    """도메인이 정해진 값 목록을 쓰는 축은 저장 쪽도 같은 제약을 가져야 한다.

    한 축만 자유 문자열로 남으면 "앱을 거치지 않는 쓰기도 막는다"는 저장 모델의 주장이 그
    축에서만 조용히 깨진다 — 실제로 경력 조건이 그랬다.
    """
    from enum import StrEnum

    from sqlalchemy import Enum as SaEnum

    enum_columns = {
        column.name: column.type
        for table in Base.metadata.sorted_tables
        for column in table.columns
    }

    offenders = []
    for holder in (domain.Opportunity, domain.Eligibility, domain.JobDetails, domain.RegionRef):
        for f in dataclass_fields(holder):
            candidates = [f.type, *get_args(f.type)]
            is_enum = any(
                isinstance(c, type) and issubclass(c, StrEnum)
                for c in candidates
                if isinstance(c, type)
            )
            if not is_enum:
                continue
            column_type = enum_columns.get(f.name)
            if column_type is not None and not isinstance(column_type, SaEnum):
                offenders.append(f"{holder.__name__}.{f.name}")

    assert offenders == [], f"저장 쪽이 값 목록 제약을 갖지 않는 축: {offenders}"


@pytest.mark.parametrize(
    "path",
    [
        "refined_by_pipeline_version",
        "schema_version",
        "processing_version",
    ],
)
def test_refinement_gating_fields_survive_into_the_new_structure(path):
    """개편 계획이 "전부 유지한다"고 한 장치다.

    이 값들이 없으면 "처리 파이프라인 버전을 올리면 기존 문서가 자동으로 다시 정제돼 들어온다"는
    전제가 성립하지 않는다 — 그 전제 위에서 데이터 이관 단계를 없앴으므로, 빠지면 계획 전체가
    무너진다.
    """
    assert path in {f.name for f in dataclass_fields(domain.Opportunity)}
    assert path in _all_storage_column_names()


def test_per_source_refinement_hash_is_kept_per_source():
    """원문은 출처마다 따로 바뀐다. 기회 전체에 하나만 두면 한 출처만 바뀌었는데 전부 다시
    정제하거나, 반대로 바뀐 출처를 건너뛰게 된다."""
    assert "refined_from_content_hash" in {
        f.name for f in dataclass_fields(domain.OpportunitySource)
    }
    assert "refined_from_content_hash" not in {f.name for f in dataclass_fields(domain.Opportunity)}


def test_optional_domain_fields_have_defaults():
    """필수 필드가 늘어나면 수집·정제 단계에서 채울 수 없는 값이 생긴다 — 계약을 고정한다."""
    required = [
        f.name
        for f in dataclass_fields(domain.Opportunity)
        if f.default is MISSING and f.default_factory is MISSING
    ]
    assert required == ["opportunity_id", "type", "title", "period", "sources"]
