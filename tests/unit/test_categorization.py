"""
카테고리 재분류(src/core/services/refinement/categorization.py) 테스트 — 해피/엣지 케이스.
ANTHROPIC_API_KEY 없이 RefinementAIClient를 모킹해 검증한다.
"""

from unittest.mock import MagicMock

from src.core.services.refinement.ai_client import StructuredExtractionResult
from src.core.services.refinement.categorization import CATEGORY_CHOICES, classify_category
from src.shared.errors.refinement import RefinementAIError

_YOUTHCENTER_RAW_DOC = {
    "source": "youthcenter",
    "policy_id": "1",
    "title": "청년 창업 지원금",
    "keyword": "창업",
    "category_large": None,
    "category_medium": None,
    "description": "청년 창업가에게 초기 자금을 지원",
    "support_content": None,
    "apply_method": None,
    "screening_method": None,
    "apply_url": None,
    "ref_url": None,
    "submit_documents": None,
    "supervising_org": None,
    "operating_org": None,
    "support_scale_count": None,
    "target_min_age": None,
    "target_max_age": None,
    "additional_qualification": None,
    "view_count": None,
    "first_registered_at": None,
    "last_modified_at": None,
    "period_status": "ongoing",
    "period_start": None,
    "period_end": None,
    "period_basis": None,
    "raw_period_text": None,
}


def _client_returning(data: dict) -> MagicMock:
    client = MagicMock()
    client.extract_structured.return_value = StructuredExtractionResult(
        data=data, model="claude-haiku-4-5-20251001", stop_reason="tool_use"
    )
    return client


def test_all_eight_categories_are_defined_and_valid_values():
    assert len(CATEGORY_CHOICES) == 8
    assert "contest" in CATEGORY_CHOICES
    assert "startup-support" in CATEGORY_CHOICES


def test_happy_path_returns_classified_category():
    client = _client_returning({"category": "startup-support", "confidence": 0.88})

    result = classify_category("youthcenter", _YOUTHCENTER_RAW_DOC, client=client)

    assert result.category == "startup-support"
    assert result.confidence == 0.88
    assert result.skipped_reason is None


def test_skips_ai_call_when_raw_text_is_empty():
    empty_doc = {**_YOUTHCENTER_RAW_DOC, "title": None, "keyword": None, "description": None}
    client = MagicMock()

    result = classify_category("youthcenter", empty_doc, client=client)

    client.extract_structured.assert_not_called()
    assert result.skipped_reason == "no_text"
    assert result.category is None


def test_category_outside_the_fixed_choices_is_treated_as_parse_error():
    """tool_choice의 enum 제약이 있어도, 모델이 그걸 어긴 응답을 보내는 극단적 경우까지
    방어한다(structured_extraction.py의 B1과 같은 원칙)."""
    client = _client_returning({"category": "존재하지-않는-카테고리", "confidence": 0.9})

    result = classify_category("youthcenter", _YOUTHCENTER_RAW_DOC, client=client)

    assert result.skipped_reason == "parse_error"
    assert result.category is None


def test_non_dict_response_is_treated_as_parse_error():
    client = MagicMock()
    client.extract_structured.return_value = StructuredExtractionResult(
        data=None,
        model="claude-haiku-4-5-20251001",
        stop_reason="tool_use",  # type: ignore[arg-type]
    )

    result = classify_category("youthcenter", _YOUTHCENTER_RAW_DOC, client=client)

    assert result.skipped_reason == "parse_error"


def test_real_api_failure_is_skipped_not_crashed():
    """structured_extraction.py와 동일한 회귀 — 실제 API 호출 실패가 배치를 죽이면 안 된다."""
    client = MagicMock()
    client.extract_structured.side_effect = RefinementAIError("simulated network error")

    result = classify_category("youthcenter", _YOUTHCENTER_RAW_DOC, client=client)

    assert result.skipped_reason == "api_error"
    assert result.category is None


def test_non_numeric_confidence_defaults_to_zero_but_category_is_kept():
    client = _client_returning({"category": "housing", "confidence": "모름"})

    result = classify_category("youthcenter", _YOUTHCENTER_RAW_DOC, client=client)

    assert result.category == "housing"
    assert result.confidence == 0.0
    assert result.skipped_reason is None
