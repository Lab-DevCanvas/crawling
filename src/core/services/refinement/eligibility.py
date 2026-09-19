"""
자격 구조화 — `src/core/services/refinement/structured_extraction.py`가 뽑은 `eligibility_description`
(자연어 서술)을 규칙 트리(`EligibilityRule`)로 구조화한다. 지원하는 조건 유형은 age/region/
education/employment/income/date 6종이고, 그 목록의 유일 진실은 이 파일의 `_TASK_INSTRUCTIONS`와
`src/core/types/persistence/common_activity.py`의 `EligibilityCondition.field` 설명이다.

규칙 트리 표현: AND/OR/NOT/BETWEEN/IN 연산자를 완전한 재귀 트리 대신 2단
구조(그룹 간 AND, 그룹 내부 OR)로 표현한다 — `src/core/types/persistence/common_activity.py`의
`EligibilityRule`/`EligibilityRuleGroup`/`EligibilityCondition` docstring 참고. `NOT`은 개별
조건의 `negate` 플래그로 표현한다.

**알려진 표현력 한계**: 이 구조는 AND-of-OR(그룹 간 AND, 그룹 내부
OR — 논리학의 CNF에 해당)만 표현할 수 있다. "(대학생이면서 학점 3.0 이상) 또는 (일반인이면서
경력 3년 이상)"처럼 OR로 묶인 두 조건 묶음(DNF, OR-of-AND)이 자격조건에 나오면 이 구조로는
정확히 표현할 수 없다 — 억지로 CNF로 전개(De Morgan)하면 조건이 중복·왜곡된다. 이런 "이중
트랙" 자격조건을 만나면, 모델이 무리하게 끼워맞추지 않고 `manual_checks`로 떨어뜨리거나
confidence를 낮게 보고하도록 `_TASK_INSTRUCTIONS`가 유도하지만, 실제로 그렇게 동작하는지는
`ANTHROPIC_API_KEY` 발급 후 실제 데이터로 관찰이 필요하다(모킹 테스트로는 모델의 실제 판단을
확인할 수 없음).

자동 판정이 안 되는 조건(예: "심사위원 재량 판단")은 억지로 규칙화하지 않고 `manual_checks`에
원문 서술 그대로 남긴다 — 근거 없이 규칙을 지어내는 것보다 "사람이 봐야 한다"고 정직하게
표시하는 쪽이 "근거 없는 확정 금지" 원칙에 부합한다(`docs/data-refinement.md` 참고).
"""

from __future__ import annotations

from dataclasses import dataclass

from src.core.services.refinement.ai_client import RefinementAIClient
from src.core.types.persistence.common_activity import (
    EligibilityCondition,
    EligibilityRule,
    EligibilityRuleGroup,
)
from src.shared.errors.refinement import RefinementAIError

ELIGIBILITY_FIELDS: tuple[str, ...] = ("age", "region", "education", "employment", "income", "date")
_OPERATORS: tuple[str, ...] = ("IN", "BETWEEN", "EQ")

_TOOL_NAME = "structure_eligibility"

_TASK_INSTRUCTIONS = (
    "너는 자격조건 서술을 규칙으로 구조화하는 변환기다. 조건은 6종 유형 중 하나여야 한다: "
    + ", ".join(ELIGIBILITY_FIELDS)
    + ". 각 조건은 연산자(IN=허용 목록, BETWEEN=[최소,최대], "
    "EQ=단일값)와 근거 문장을 가진다. 자동으로 규칙화할 수 없는 조건(예: '심사위원 재량', "
    "'추가 서류 제출 시 우대')은 규칙으로 만들지 말고 manual_checks에 원문 그대로 남겨라 — "
    "억지로 규칙을 지어내지 마라. 그룹 안의 조건들은 OR, 그룹 사이는 AND로 해석된다(이 구조는 "
    "그룹 간 AND, 그룹 내부 OR만 표현 가능하다 — 예를 들어 '(대학생이면서 학점 3.0 이상) 또는 "
    "(일반인이면서 경력 3년 이상)'처럼 OR로 묶인 두 조건 묶음은 이 구조로 정확히 표현할 수 없다. "
    "그런 경우 억지로 끼워맞추지 말고 confidence를 낮게 보고하거나 manual_checks로 옮겨라)."
)

_CONDITION_SCHEMA = {
    "type": "object",
    "required": ["field", "operator", "value", "negate", "evidence"],
    "properties": {
        "field": {"type": "string", "enum": list(ELIGIBILITY_FIELDS)},
        "operator": {"type": "string", "enum": list(_OPERATORS)},
        "value": {"type": "array", "items": {"type": ["string", "number"]}},
        "negate": {"type": "boolean"},
        "evidence": {"type": ["string", "null"]},
    },
}

_INPUT_SCHEMA: dict = {
    "type": "object",
    "required": ["groups", "manual_checks", "confidence"],
    "properties": {
        "groups": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["conditions"],
                "properties": {"conditions": {"type": "array", "items": _CONDITION_SCHEMA}},
            },
        },
        "manual_checks": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
}


@dataclass
class EligibilityResult:
    rule: EligibilityRule | None
    confidence: float
    skipped_reason: str | None = None  # "no_text" | "parse_error" | "api_error"


def _empty_result(*, skipped_reason: str) -> EligibilityResult:
    return EligibilityResult(rule=None, confidence=0.0, skipped_reason=skipped_reason)


def _safe_condition(raw: object) -> EligibilityCondition | None:
    if not isinstance(raw, dict):
        return None
    field_name = raw.get("field")
    operator = raw.get("operator")
    if field_name not in ELIGIBILITY_FIELDS or operator not in _OPERATORS:
        return None
    value = raw.get("value")
    if not isinstance(value, list):
        return None
    negate = raw.get("negate")
    if not isinstance(negate, bool):
        negate = False
    evidence = raw.get("evidence")
    if not isinstance(evidence, str):
        evidence = None
    return EligibilityCondition(
        field=field_name, operator=operator, value=value, negate=negate, evidence=evidence
    )


def _safe_groups(raw_groups: object) -> list[EligibilityRuleGroup]:
    groups = []
    for raw_group in raw_groups if isinstance(raw_groups, list) else []:
        if not isinstance(raw_group, dict):
            continue
        conditions = [
            c
            for c in (_safe_condition(rc) for rc in raw_group.get("conditions") or [])
            if c is not None
        ]
        if conditions:  # 조건이 하나도 안 남은 그룹은 버린다(EligibilityRuleGroup docstring 참고)
            groups.append(EligibilityRuleGroup(conditions=conditions))
    return groups


def _evidence_completeness_cap(rule: EligibilityRule) -> float:
    """ "근거 없는 확정 금지" 원칙 — 조건이 있는데 evidence가 비어 있으면 confidence 상한을
    낮춘다(structured_extraction.py와 동일한 원칙)."""
    for group in rule.groups:
        for condition in group.conditions:
            if not condition.evidence or not condition.evidence.strip():
                return 0.4
    return 1.0


def structure_eligibility(
    eligibility_description: str | None, *, client: RefinementAIClient | None = None
) -> EligibilityResult:
    """자연어 자격조건 서술 하나를 규칙 트리로 구조화한다. `eligibility_description`이 없으면
    (구조화 추출이 원문에서 자격조건 서술 자체를 못 찾은 경우) AI 호출을 생략한다."""
    if not eligibility_description or not eligibility_description.strip():
        return _empty_result(skipped_reason="no_text")

    ai_client = client or RefinementAIClient()
    try:
        result = ai_client.extract_structured(
            task_instructions=_TASK_INSTRUCTIONS,
            untrusted_document=eligibility_description,
            tool_name=_TOOL_NAME,
            input_schema=_INPUT_SCHEMA,
        )
    except RefinementAIError:
        return _empty_result(skipped_reason="api_error")

    data = result.data
    if not isinstance(data, dict):
        return _empty_result(skipped_reason="parse_error")

    try:
        groups = _safe_groups(data.get("groups"))
        manual_checks = [m for m in (data.get("manual_checks") or []) if isinstance(m, str)]
        model_confidence = float(data.get("confidence", 0.0))
    except (TypeError, ValueError):
        return _empty_result(skipped_reason="parse_error")

    rule = EligibilityRule(groups=groups, manual_checks=manual_checks)
    final_confidence = min(model_confidence, _evidence_completeness_cap(rule))

    return EligibilityResult(rule=rule, confidence=final_confidence)
