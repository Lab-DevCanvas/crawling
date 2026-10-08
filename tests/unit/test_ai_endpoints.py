"""AI 공급자 공통 전송 테스트 — 주소 조립과 **실패 변환**을 본다.

실패 변환이 이 모듈의 존재 이유 중 하나다. 틀리면 공급자 예외가 그대로 올라가 호출부가 벤더
예외 타입을 알아야 하고, 재시도할 실패와 포기할 실패를 가리지 못한다.

공급자 응답 본문이 예외 메시지에 섞이지 않는지도 함께 본다 — 본문에는 키나 내부 식별자가
들어올 수 있고, 예외 메시지는 로그를 타고 퍼진다.
"""

import httpx
import pytest

from src.infra.ai_endpoints import generative_url, post_json, ranking_url
from src.shared.errors.ai_search import AIProviderError

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def _post(handler, *, timeout: float = 5.0):
    return await post_json(
        "https://example.test/v1/models/m:generateContent",
        {"x": 1},
        headers={"x-goog-api-key": "key"},
        timeout=timeout,
        transport=httpx.MockTransport(handler),
        provider="테스트 공급자",
    )


# ---------------------------------------------------------------------------
# 주소 조립
# ---------------------------------------------------------------------------
def test_generative_url_puts_the_model_in_the_path():
    assert (
        generative_url("https://example.test/v1", "gemini-2.5-flash", "generateContent")
        == "https://example.test/v1/models/gemini-2.5-flash:generateContent"
    )


def test_ranking_url_puts_the_project_in_the_path():
    assert ranking_url("https://example.test/v1", "my-project") == (
        "https://example.test/v1/projects/my-project"
        "/locations/global/rankingConfigs/default_ranking_config:rank"
    )


@pytest.mark.parametrize("bad", ["", "../escape", "a/b", "a b", "모델"])
def test_a_model_name_that_could_leave_the_path_is_rejected(bad):
    """주소 경로를 벗어나게 만드는 값은 보내기 전에 거절한다 — 나간 뒤에는 추적하기 어렵다."""
    with pytest.raises(AIProviderError):
        generative_url("https://example.test/v1", bad, "generateContent")


# ---------------------------------------------------------------------------
# 실패 변환
# ---------------------------------------------------------------------------
async def test_a_successful_object_response_is_returned():
    result = await _post(lambda request: httpx.Response(200, json={"ok": True}))

    assert result == {"ok": True}


@pytest.mark.parametrize("status", [400, 401, 429, 500, 503])
async def test_an_error_status_becomes_a_provider_error_carrying_the_status(status):
    """상태코드를 보존해야 호출부가 재시도할 실패와 포기할 실패를 가린다."""
    with pytest.raises(AIProviderError) as caught:
        await _post(lambda request: httpx.Response(status, json={"error": "자세한 내용"}))

    assert caught.value.status_code == status
    assert str(status) in str(caught.value)


async def test_the_provider_response_body_does_not_leak_into_the_message():
    """본문에는 키나 내부 식별자가 섞여 나올 수 있고, 예외 메시지는 로그를 타고 퍼진다."""
    secret = "sk-super-secret-value"

    with pytest.raises(AIProviderError) as caught:
        await _post(lambda request: httpx.Response(403, json={"error": {"message": secret}}))

    assert secret not in str(caught.value)


async def test_a_timeout_becomes_a_provider_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("너무 느리다", request=request)

    with pytest.raises(AIProviderError, match="대기 시간"):
        await _post(handler)


async def test_a_transport_failure_becomes_a_provider_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("연결할 수 없다", request=request)

    with pytest.raises(AIProviderError, match="요청에 실패"):
        await _post(handler)


async def test_a_non_object_json_body_is_a_provider_error():
    """공급자가 객체가 아닌 것을 돌려주면 그 뒤의 키 접근이 엉뚱한 곳에서 터진다 — 여기서 막는다."""
    with pytest.raises(AIProviderError, match="요청에 실패"):
        await _post(lambda request: httpx.Response(200, json=[1, 2, 3]))


async def test_a_body_that_is_not_json_is_a_provider_error():
    with pytest.raises(AIProviderError, match="요청에 실패"):
        await _post(lambda request: httpx.Response(200, text="<html>오류 페이지</html>"))


async def test_a_header_value_that_cannot_be_sent_becomes_a_provider_error():
    """헤더에 실을 수 없는 값(비ASCII)이 들어오면 요청을 만드는 단계에서 실패한다.

    이 테스트를 쓰다가 실제로 걸렸다 — 가짜 토큰에 한글을 넣었더니 요청이 나가지 못했다.
    그대로 올라가면 호출부가 전송 계층 예외를 처리해야 하므로, 여기서 공급자 예외로 바꾼다.
    """
    with pytest.raises(AIProviderError, match="요청에 실패"):
        await post_json(
            "https://example.test/v1/models/m:generateContent",
            {"x": 1},
            headers={"Authorization": "Bearer 한글토큰"},
            timeout=5.0,
            transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})),
            provider="테스트 공급자",
        )
