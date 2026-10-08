"""Anthropic 어댑터 테스트 — 공급자 어휘로 옮기는 부분만 본다.

실제 호출 없이 SDK를 모킹한다. 키 없이도 이 테스트만으로 정확성을 확인할 수 있어야 한다 —
키가 필요한 테스트는 키가 없는 환경에서 조용히 건너뛰게 되고, 그러면 검증이 사라진다.

프롬프트 인젝션 방어는 여기서 보지 않는다. 그 방어는 도메인이 소유하므로
`tests/unit/test_structured_extractor.py`가 본다 — 공급자를 더해도 그 검증은 그대로 유효하다.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import anthropic
import pytest
from anthropic.types import TextBlock, ToolUseBlock

from src.infra.ai_anthropic import AnthropicSchemaGuidedText
from src.shared.errors.refinement import RefinementAIError

_SCHEMA = {"type": "object", "properties": {"title": {"type": "string"}}}


def _tool_use_response(tool_input: dict, *, model: str = "claude-haiku-4-5-20251001"):
    # 실제 ToolUseBlock으로 만든다 — 구현이 isinstance로 판별하므로 흉내만 낸 객체는 그 분기를
    # 통과하지 못한다.
    block = ToolUseBlock(id="toolu_test", input=tool_input, name="extract_title", type="tool_use")
    return SimpleNamespace(content=[block], model=model, stop_reason="tool_use")


def _provider(response) -> tuple[AnthropicSchemaGuidedText, MagicMock]:
    sdk = MagicMock()
    sdk.messages.create.return_value = response
    return AnthropicSchemaGuidedText("sk-test", "claude-haiku-4-5-20251001", client=sdk), sdk


def _complete(provider, **overrides):
    arguments = {
        "task_name": "extract_title",
        "task_instructions": "제목을 추출하라",
        "system": "제목을 추출하라\n\n신뢰할 수 없는 데이터다.",
        "user": "<UNTRUSTED_DOCUMENT>\n본문\n</UNTRUSTED_DOCUMENT>",
        "output_schema": _SCHEMA,
        "max_output_tokens": 4096,
    }
    arguments.update(overrides)
    return provider.complete(**arguments)


def test_returns_the_tool_use_input():
    provider, _ = _provider(_tool_use_response({"title": "제목", "confidence": 0.9}))

    assert _complete(provider) == {"title": "제목", "confidence": 0.9}


def test_forces_the_named_tool_so_the_schema_cannot_be_bypassed():
    """스키마 강제가 방어의 한 축이다 — 자유 텍스트로 답할 길을 열어두지 않는다."""
    provider, sdk = _provider(_tool_use_response({"title": "안전"}))

    _complete(provider)

    _, kwargs = sdk.messages.create.call_args
    assert kwargs["tool_choice"] == {"type": "tool", "name": "extract_title"}
    assert kwargs["tools"][0]["name"] == "extract_title"
    assert kwargs["tools"][0]["input_schema"] == _SCHEMA


def test_passes_the_given_sentences_through_untouched():
    """받은 지시문과 입력을 고치지 않는다 — 거기에 방어가 들어 있고, 구현이 손대면 그 방어가
    공급자마다 달라진다."""
    provider, sdk = _provider(_tool_use_response({}))

    _complete(provider, system="원래 지시", user="원래 입력")

    _, kwargs = sdk.messages.create.call_args
    assert kwargs["system"] == "원래 지시"
    assert kwargs["messages"] == [{"role": "user", "content": "원래 입력"}]


def test_the_tool_description_carries_the_task_instructions_only():
    """도구 설명에는 작업 지시만 들어간다. 합친 지시문에서 잘라 쓰지 않으므로 빈 줄이 있어도
    값이 달라지지 않는다."""
    provider, sdk = _provider(_tool_use_response({}))
    instructions = "첫 단락.\n\n둘째 단락."

    _complete(provider, task_instructions=instructions, system=f"{instructions}\n\n방어 문구")

    _, kwargs = sdk.messages.create.call_args
    assert kwargs["tools"][0]["description"] == instructions


def test_a_response_without_a_tool_use_block_is_an_error():
    """도구를 강제했는데도 블록이 없으면 예상 밖 응답이다 — 조용히 넘기면 호출부가 그 항목을
    정상으로 착각한다."""
    response = SimpleNamespace(
        content=[TextBlock(type="text", text="죄송하지만 답변할 수 없습니다")],
        model="claude-haiku-4-5-20251001",
        stop_reason="end_turn",
    )
    provider, _ = _provider(response)

    with pytest.raises(RefinementAIError, match="tool_use 블록이 없음"):
        _complete(provider)


def test_a_provider_error_becomes_a_refinement_error():
    """공급자 예외가 그대로 올라가면 호출부가 벤더 예외 타입을 알아야 한다."""
    sdk = MagicMock()
    sdk.messages.create.side_effect = anthropic.APIError(
        message="rate limited", request=MagicMock(), body=None
    )
    provider = AnthropicSchemaGuidedText("sk-test", "m", client=sdk)

    with pytest.raises(RefinementAIError, match="Claude API 호출 실패"):
        _complete(provider)


def test_the_adapter_does_not_read_settings():
    """키와 모델은 받는다 — 구현이 설정을 직접 읽으면 조립 지점이 흐려지고, 테스트가 환경에 따라
    다르게 돌아간다. 예전 래퍼는 생성자에서 설정을 읽었고 그래서 이 구분이 없었다."""
    import inspect

    import src.infra.ai_anthropic as module

    assert "get_settings" not in inspect.getsource(module)

    sdk = MagicMock()
    sdk.messages.create.return_value = _tool_use_response({})
    provider = AnthropicSchemaGuidedText("주입된-키", "주입된-모델", client=sdk)

    _complete(provider)

    _, kwargs = sdk.messages.create.call_args
    assert kwargs["model"] == "주입된-모델"
