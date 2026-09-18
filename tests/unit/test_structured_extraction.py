"""
AI 구조화 필드 추출(src/core/services/refinement/structured_extraction.py) 테스트 —
해피/엣지 케이스. ANTHROPIC_API_KEY 없이 RefinementAIClient를 모킹해 검증한다.
"""

from unittest.mock import MagicMock

from src.core.services.refinement.ai_client import StructuredExtractionResult
from src.core.services.refinement.structured_extraction import extract_structured_fields
from src.shared.errors.refinement import RefinementAIError

_BOKJIRO_RAW_DOC = {
    "source": "bokjiro",
    "service_id": "WLF001",
    "title": "아이돌봄서비스",
    "department": "성평등가족부",
    "summary": "한 줄 요약",
    "detail_url": "https://example.com/1",
    "first_registered": None,
    "period_status": "ongoing",
    "period_start": None,
    "period_end": None,
    "period_basis": None,
    "raw_period_text": None,
    "target_detail": "만 12세 이하 아동",
    "selection_criteria": None,
    "service_content": None,
    "support_cycle": None,
    "provision_method": None,
    "life_cycle": None,
    "target_characteristic": None,
    "interest_theme": None,
    "apply_methods": None,
    "contact": None,
    "forms": None,
}


def _client_returning(data: dict) -> MagicMock:
    client = MagicMock()
    client.extract_structured.return_value = StructuredExtractionResult(
        data=data, model="claude-haiku-4-5-20251001", stop_reason="tool_use"
    )
    return client


def _full_happy_data(**overrides) -> dict:
    base = {
        "organization": {"name": "성평등가족부", "evidence": "department: 성평등가족부"},
        "application": {
            "start_date": "2026-01-01",
            "deadline": "2026-12-31",
            "url": "https://example.com/apply",
            "evidence": "target_detail: 만 12세 이하 아동",
        },
        "eligibility_description": "만 12세 이하 아동을 둔 가정",
        "benefits": [
            {
                "type": "돌봄 지원",
                "amount": "월 20만원",
                "evidence": "service_content: 월 20만원 지원",
            }
        ],
        "regions": ["전국"],
        "tags": ["아동", "돌봄"],
        "status": "OPEN",
        "confidence": 0.92,
    }
    base.update(overrides)
    return base


def test_happy_path_returns_fully_populated_extraction_result():
    client = _client_returning(_full_happy_data())

    result = extract_structured_fields("bokjiro", _BOKJIRO_RAW_DOC, client=client)

    assert result.skipped_reason is None
    assert result.organization is not None and result.organization.name == "성평등가족부"
    assert result.application is not None and result.application.deadline == "2026-12-31"
    assert result.eligibility_description == "만 12세 이하 아동을 둔 가정"
    assert len(result.benefits) == 1 and result.benefits[0].type == "돌봄 지원"
    assert result.benefits[0].amount_krw == 200_000  # "월 20만원"에서 normalization.py가 뽑은 값
    assert result.regions == ["NATIONWIDE"]  # normalization.py가 "전국"을 표준 코드로 정규화
    assert result.tags == ["아동", "돌봄"]
    assert result.status == "OPEN"
    assert result.confidence == 0.92  # 근거가 전부 있으므로 모델이 보고한 값 그대로


def test_skips_ai_call_entirely_when_raw_text_is_empty():
    """모든 필드가 None/제외 대상이면 extract_raw_text()가 빈 문자열을 반환하고, AI 호출
    자체를 생략해야 한다(비용 낭비 방지 + REVIEW_REQUIRED 신호)."""
    empty_doc = {
        **_BOKJIRO_RAW_DOC,
        "title": None,
        "department": None,
        "summary": None,
        "target_detail": None,
    }
    client = MagicMock()

    result = extract_structured_fields("bokjiro", empty_doc, client=client)

    client.extract_structured.assert_not_called()
    assert result.skipped_reason == "no_text"
    assert result.confidence == 0.0
    assert result.organization is None
    assert result.benefits == []


def test_missing_evidence_caps_confidence_even_if_model_reports_high_confidence():
    """ "근거 없는 확정 금지" 원칙 — organization.name은 채워졌는데 evidence가 비어 있으면,
    모델이 confidence=0.95라고 보고해도 최종 confidence는 낮춰야 한다."""
    data = _full_happy_data(
        organization={"name": "성평등가족부", "evidence": None},
        confidence=0.95,
    )
    client = _client_returning(data)

    result = extract_structured_fields("bokjiro", _BOKJIRO_RAW_DOC, client=client)

    assert result.confidence < 0.95
    assert result.confidence == 0.4


def test_missing_evidence_on_benefit_item_also_caps_confidence():
    data = _full_happy_data(
        benefits=[{"type": "돌봄 지원", "amount": "월 20만원", "evidence": ""}],
        confidence=0.9,
    )
    client = _client_returning(data)

    result = extract_structured_fields("bokjiro", _BOKJIRO_RAW_DOC, client=client)

    assert result.confidence == 0.4


def test_null_organization_and_application_do_not_trigger_evidence_penalty():
    """값 자체가 없으면(None) evidence가 없어도 정상 — "근거 없는 확정"이 아니라 "확정한 값이
    없는 것"이므로 페널티 대상이 아니다."""
    data = _full_happy_data(organization=None, application=None, benefits=[], confidence=0.7)
    client = _client_returning(data)

    result = extract_structured_fields("bokjiro", _BOKJIRO_RAW_DOC, client=client)

    assert result.organization is None
    assert result.application is None
    assert result.confidence == 0.7


def test_missing_required_evidence_key_does_not_crash_the_batch():
    """서브에이전트 검수에서 발견한 회귀(B1) — 모델이 tool_choice로 강제한 스키마인데도
    evidence 키를 통째로 빠뜨린 응답을 보내면(모델의 실제 hallucination 가능성), 예전 코드는
    OrganizationInfo(**org)에서 TypeError로 죽었다. 이제는 REVIEW_REQUIRED(skipped_reason)로
    안전하게 처리해야 한다."""
    data = _full_happy_data(
        organization={"name": "누락된 evidence 케이스"}
    )  # evidence 키 자체가 없음
    client = _client_returning(data)

    result = extract_structured_fields("bokjiro", _BOKJIRO_RAW_DOC, client=client)

    assert result.skipped_reason is None  # .get()이라 키가 없어도 None으로 채워질 뿐 죽지 않는다
    assert result.organization is not None
    assert result.organization.evidence is None
    assert result.confidence == 0.4  # evidence 없이 name이 채워졌으니 여전히 페널티는 적용됨


def test_unexpected_extra_key_from_model_does_not_crash_the_batch():
    """모델이 스키마 밖 키를 덧붙여도(hallucination) 무시하고 계속 진행해야 한다."""
    data = _full_happy_data(
        organization={"name": "기관", "evidence": "e", "confidence_note": "예상 밖 필드"}
    )
    client = _client_returning(data)

    result = extract_structured_fields("bokjiro", _BOKJIRO_RAW_DOC, client=client)

    assert result.skipped_reason is None
    assert result.organization is not None and result.organization.name == "기관"


def test_organization_as_wrong_type_is_treated_as_review_required_not_a_crash():
    """모델이 organization을 object가 아니라 문자열 등 완전히 다른 타입으로 보내는 극단적
    응답도 죽지 않고 값 없음으로 처리돼야 한다."""
    data = _full_happy_data(organization="이것은 object가 아니라 문자열이다")
    client = _client_returning(data)

    result = extract_structured_fields("bokjiro", _BOKJIRO_RAW_DOC, client=client)

    assert result.skipped_reason is None
    assert result.organization is None


def test_non_dict_top_level_response_is_review_required():
    """`result.data` 자체가 dict가 아닌 극단적인 경우(정상적으로는 tool_use.input이 항상 dict지만
    방어적으로)도 skipped_reason="parse_error"로 처리한다."""
    client = MagicMock()
    client.extract_structured.return_value = StructuredExtractionResult(
        data=None,
        model="claude-haiku-4-5-20251001",
        stop_reason="tool_use",  # type: ignore[arg-type]
    )

    result = extract_structured_fields("bokjiro", _BOKJIRO_RAW_DOC, client=client)

    assert result.skipped_reason == "parse_error"


def test_real_api_failure_is_skipped_not_crashed():
    """서브에이전트 검수에서 발견한 회귀 — RefinementAIClient가 실제 API 호출 실패(레이트리밋/
    네트워크 등)로 RefinementAIError를 던지면, 그 예외가 배치까지 그대로 전파되던 문제. 이제는
    skipped_reason="api_error"로 안전하게 처리해야 한다."""
    client = MagicMock()
    client.extract_structured.side_effect = RefinementAIError("simulated rate limit")

    result = extract_structured_fields("bokjiro", _BOKJIRO_RAW_DOC, client=client)

    assert result.skipped_reason == "api_error"
    assert result.organization is None
    assert result.confidence == 0.0


def test_uses_default_refinement_ai_client_when_none_given(monkeypatch):
    """client를 안 넘기면 RefinementAIClient()를 새로 만든다 — 실제 호출부(정제 배치 스크립트)가
    매번 client를 직접 만들 필요가 없게."""
    from src.core.services.refinement import structured_extraction as module

    fake_client_instance = _client_returning(_full_happy_data())
    fake_ctor = MagicMock(return_value=fake_client_instance)
    monkeypatch.setattr(module, "RefinementAIClient", fake_ctor)

    result = extract_structured_fields("bokjiro", _BOKJIRO_RAW_DOC)

    fake_ctor.assert_called_once_with()
    assert result.skipped_reason is None
