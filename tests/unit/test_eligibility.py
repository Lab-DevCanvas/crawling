"""
자격 구조화(src/core/services/refinement/eligibility.py) 테스트 — 해피/엣지 케이스.
ANTHROPIC_API_KEY 없이 RefinementAIClient를 모킹해 검증한다.
"""

from unittest.mock import MagicMock

from src.core.services.refinement.ai_client import StructuredExtractionResult
from src.core.services.refinement.eligibility import structure_eligibility
from src.shared.errors.refinement import RefinementAIError


def _client_returning(data: dict) -> MagicMock:
    client = MagicMock()
    client.extract_structured.return_value = StructuredExtractionResult(
        data=data, model="claude-haiku-4-5-20251001", stop_reason="tool_use"
    )
    return client


def test_happy_path_builds_and_of_or_groups():
    """(만 19~39세) AND (서울 또는 경기 거주) 형태 — 그룹 간 AND, 그룹 내부 OR."""
    data = {
        "groups": [
            {
                "conditions": [
                    {
                        "field": "age",
                        "operator": "BETWEEN",
                        "value": [19, 39],
                        "negate": False,
                        "evidence": "만 19~39세",
                    }
                ]
            },
            {
                "conditions": [
                    {
                        "field": "region",
                        "operator": "IN",
                        "value": ["서울", "경기"],
                        "negate": False,
                        "evidence": "서울/경기 거주자",
                    }
                ]
            },
        ],
        "manual_checks": [],
        "confidence": 0.9,
    }
    client = _client_returning(data)

    result = structure_eligibility("만 19~39세, 서울/경기 거주자", client=client)

    assert result.skipped_reason is None
    assert result.rule is not None
    assert len(result.rule.groups) == 2
    assert result.rule.groups[0].conditions[0].field == "age"
    assert result.rule.groups[0].conditions[0].operator == "BETWEEN"
    assert result.rule.groups[1].conditions[0].value == ["서울", "경기"]
    assert result.confidence == 0.9


def test_not_operator_represented_as_negate_flag():
    data = {
        "groups": [
            {
                "conditions": [
                    {
                        "field": "employment",
                        "operator": "IN",
                        "value": ["재직중"],
                        "negate": True,  # "재직 중이 아닌 자" = NOT(재직중)
                        "evidence": "재직 중인 자는 제외",
                    }
                ]
            }
        ],
        "manual_checks": [],
        "confidence": 0.85,
    }
    client = _client_returning(data)

    result = structure_eligibility("재직 중인 자는 제외", client=client)

    assert result.rule is not None
    assert result.rule.groups[0].conditions[0].negate is True


def test_unstructurable_condition_goes_to_manual_checks_not_forced_into_a_rule():
    data = {"groups": [], "manual_checks": ["심사위원 재량으로 추가 선발 가능"], "confidence": 0.8}
    client = _client_returning(data)

    result = structure_eligibility("심사위원 재량으로 추가 선발 가능", client=client)

    assert result.rule is not None
    assert result.rule.groups == []
    assert result.rule.manual_checks == ["심사위원 재량으로 추가 선발 가능"]


def test_skips_ai_call_when_description_is_none():
    client = MagicMock()

    result = structure_eligibility(None, client=client)

    client.extract_structured.assert_not_called()
    assert result.skipped_reason == "no_text"
    assert result.rule is None


def test_skips_ai_call_when_description_is_blank():
    client = MagicMock()

    result = structure_eligibility("   ", client=client)

    client.extract_structured.assert_not_called()
    assert result.skipped_reason == "no_text"


def test_condition_with_invalid_field_is_dropped_not_crashed():
    data = {
        "groups": [
            {
                "conditions": [
                    {
                        "field": "존재하지-않는-필드",
                        "operator": "IN",
                        "value": ["x"],
                        "negate": False,
                        "evidence": "e",
                    }
                ]
            }
        ],
        "manual_checks": [],
        "confidence": 0.7,
    }
    client = _client_returning(data)

    result = structure_eligibility("이상한 응답", client=client)

    # 조건이 하나도 안 남은 그룹은 버려진다 — groups가 빈 리스트가 됨
    assert result.rule is not None
    assert result.rule.groups == []


def test_condition_missing_required_keys_does_not_crash():
    data = {
        "groups": [{"conditions": [{"field": "age"}]}],  # operator/value/negate/evidence 전부 없음
        "manual_checks": [],
        "confidence": 0.5,
    }
    client = _client_returning(data)

    result = structure_eligibility("불완전한 응답", client=client)

    assert result.skipped_reason is None
    assert result.rule is not None
    assert result.rule.groups == []  # operator가 없어(None) 유효하지 않은 조건이라 버려짐


def test_non_dict_response_is_treated_as_parse_error():
    client = MagicMock()
    client.extract_structured.return_value = StructuredExtractionResult(
        data=None,
        model="m",
        stop_reason="tool_use",  # type: ignore[arg-type]
    )

    result = structure_eligibility("텍스트", client=client)

    assert result.skipped_reason == "parse_error"


def test_real_api_failure_is_skipped_not_crashed():
    client = MagicMock()
    client.extract_structured.side_effect = RefinementAIError("simulated failure")

    result = structure_eligibility("텍스트", client=client)

    assert result.skipped_reason == "api_error"


def test_missing_evidence_caps_confidence():
    data = {
        "groups": [
            {
                "conditions": [
                    {
                        "field": "age",
                        "operator": "BETWEEN",
                        "value": [19, 39],
                        "negate": False,
                        "evidence": None,
                    }
                ]
            }
        ],
        "manual_checks": [],
        "confidence": 0.95,
    }
    client = _client_returning(data)

    result = structure_eligibility("만 19~39세", client=client)

    assert result.confidence == 0.4


def test_manual_checks_only_does_not_trigger_evidence_penalty():
    """규칙화된 조건이 하나도 없으면(manual_checks만 있으면) evidence 검사 대상 자체가 없다."""
    data = {"groups": [], "manual_checks": ["재량 판단"], "confidence": 0.75}
    client = _client_returning(data)

    result = structure_eligibility("재량 판단", client=client)

    assert result.confidence == 0.75
