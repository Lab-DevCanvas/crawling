"""
인가 코드를 ID 토큰으로 바꾸는 일만 고정한다.

이 모듈은 **검증을 하지 않는다.** 서명·대상·발급자·만료는 이미 `oidc_identity.py`가 본다. 여기서
또 보면 검증이 두 벌이 되고, 한쪽만 고쳐지는 날 **느슨한 쪽으로 로그인이 통과한다.** 그래서 이
확인들은 "교환이 성공·실패를 어떻게 가리는가"만 본다.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from src.infra.auth.oauth_code import (
    SCOPE,
    CodeExchangeConfig,
    authorization_url,
    exchange_for_id_token,
)
from src.infra.auth.oidc_identity import IdentityVerificationFailed

CONFIG = CodeExchangeConfig(
    client_id="client-id",
    client_secret="client-secret",
    redirect_uri="https://api.example/auth/google/callback",
    authorize_url="https://provider.example/authorize",
    token_url="https://provider.example/token",
)


def _transport(handler) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


def _exchange(handler) -> str:
    """교환을 한 번 돌린다.

    `asyncio.run`을 쓰는 이유: 이 저장소는 비동기 테스트를 그렇게 돌린다 — 추가
    플러그인에 의존하지 않으므로 환경에 따라 **표시만 붙고 돌지 않는** 일이 없다.
    """
    return asyncio.run(exchange_for_id_token(CONFIG, "the-code", transport=_transport(handler)))


# ---------------------------------------------------------------------------
# 켤 수 있는 상태인가
# ---------------------------------------------------------------------------
def test_a_complete_configuration_is_usable():
    assert CONFIG.usable


@pytest.mark.parametrize("missing", ["client_id", "client_secret", "redirect_uri"])
def test_any_missing_value_turns_the_flow_off(missing):
    """하나라도 비면 **그 길만** 꺼져야 한다 — 조용히 돌면 제공자가 거절할 때까지 모른다."""
    partial = CodeExchangeConfig(**{**CONFIG.__dict__, missing: ""})

    assert not partial.usable


def test_whitespace_does_not_count_as_a_value():
    """공백을 값으로 보면 "채웠다"고 믿으면서 교환이 실패한다."""
    partial = CodeExchangeConfig(**{**CONFIG.__dict__, "client_secret": "   "})

    assert not partial.usable


# ---------------------------------------------------------------------------
# 인가 화면 주소
# ---------------------------------------------------------------------------
def test_the_authorization_url_asks_for_an_id_token():
    """`openid`가 빠지면 교환은 성공하지만 ID 토큰이 오지 않는다 — 신원 확인 수단이 사라진다."""
    url = authorization_url(CONFIG, "state-value")

    assert "openid" in SCOPE
    assert "scope=openid" in url.replace("%20", " ").replace("+", " ") or "openid" in url


def test_the_authorization_url_carries_the_registered_callback():
    """제공자는 등록된 값과 **글자까지** 견준다 — 다르면 교환을 거절한다."""
    url = authorization_url(CONFIG, "state-value")

    assert "redirect_uri=" in url
    assert "api.example" in url


def test_the_authorization_url_asks_for_a_code():
    url = authorization_url(CONFIG, "state-value")

    assert "response_type=code" in url


def test_the_state_is_sent_even_though_it_is_not_checked_yet():
    """보내지 않으면 나중에 대조를 켤 때 제공자 쪽 설정까지 다시 건드려야 한다."""
    url = authorization_url(CONFIG, "state-value")

    assert "state=state-value" in url


# ---------------------------------------------------------------------------
# 교환
# ---------------------------------------------------------------------------
def test_a_successful_exchange_returns_the_id_token():
    token = _exchange(lambda request: httpx.Response(200, json={"id_token": "the-id-token"}))

    assert token == "the-id-token"


def test_the_exchange_sends_the_secret_and_the_code():
    """비밀값은 "이 코드를 받은 것이 정말 우리 앱인가"의 증명이다 — 빠지면 제공자가 거절한다."""
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(httpx.QueryParams(request.content.decode())))
        return httpx.Response(200, json={"id_token": "t"})

    _exchange(handler)

    assert seen["client_secret"] == "client-secret"
    assert seen["code"] == "the-code"
    assert seen["grant_type"] == "authorization_code"
    # 교환에서도 콜백 주소를 함께 보낸다 — 제공자가 처음 받은 값과 견준다.
    assert seen["redirect_uri"] == CONFIG.redirect_uri


def test_a_response_without_an_id_token_is_refused():
    """비어 있는 것을 넘기면, 범위가 바뀐 날 **아무도 아닌 사람이 들어온다.**"""
    with pytest.raises(IdentityVerificationFailed):
        _exchange(lambda request: httpx.Response(200, json={"access_token": "only"}))


def test_a_blank_id_token_is_refused():
    with pytest.raises(IdentityVerificationFailed):
        _exchange(lambda request: httpx.Response(200, json={"id_token": "   "}))


def test_a_non_json_response_is_refused():
    """제공자가 글로 답하는 경우가 있다(프록시·오류 화면) — 그것을 신원으로 읽으면 안 된다."""
    with pytest.raises(IdentityVerificationFailed):
        _exchange(lambda request: httpx.Response(200, text="not json at all"))


@pytest.mark.parametrize("status", [400, 401, 403, 500])
def test_a_failing_status_is_refused(status):
    with pytest.raises(IdentityVerificationFailed):
        _exchange(lambda request: httpx.Response(status, json={"error": "nope"}))


def test_a_network_failure_is_refused_not_leaked():
    """연결 실패를 그대로 올리면 라우터가 500을 내고, 사용자는 왜인지 알 수 없다."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("unreachable")

    with pytest.raises(IdentityVerificationFailed):
        _exchange(handler)


def test_the_refusal_does_not_say_which_check_failed():
    """어느 단계에서 틀렸는지 알려주면 "무엇을 고치면 통과하는지"를 알려주는 것과 같다."""
    messages = set()
    for response in (
        httpx.Response(400, json={"error": "invalid_grant"}),
        httpx.Response(200, json={"access_token": "only"}),
        httpx.Response(200, text="not json"),
    ):
        with pytest.raises(IdentityVerificationFailed) as raised:
            _exchange(lambda request, r=response: r)
        messages.add(str(raised.value))

    assert len(messages) == 1, f"실패 사유가 갈린다: {messages}"
