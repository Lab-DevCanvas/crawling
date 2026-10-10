"""
제공자 검증기 설정을 만드는 조립 보조를 고정한다.

이 한 함수가 틀리면 **대상(`aud`) 확인이 사라진다.** 식별자가 빈 제공자의 설정을 만들어 버리면
그 제공자 경로에서는 다른 앱용으로 발급된 토큰도 통과하는데, 그 토큰은 제공자가 정상 발급한
것이라 서명도 발급자도 맞다 — 즉 다른 검사로는 걸리지 않는다.
"""

from __future__ import annotations

import pytest

from src.core.types.account.enums import IdentityProvider
from src.infra.auth.provider_configs import (
    APPLE_ISSUERS,
    GOOGLE_ISSUERS,
    provider_configs,
)

_GOOGLE_JWKS = "https://www.googleapis.com/oauth2/v3/certs"
_APPLE_JWKS = "https://appleid.apple.com/auth/keys"


def _configs(*, google: str = "", apple: str = ""):
    return provider_configs(
        google_client_id=google,
        google_jwks_url=_GOOGLE_JWKS,
        apple_client_id=apple,
        apple_jwks_url=_APPLE_JWKS,
    )


def test_nothing_configured_yields_nothing():
    """하나도 없으면 빈 목록이다 — 조립 지점이 그것을 503으로 바꾼다."""
    assert _configs() == ()


@pytest.mark.parametrize("blank", ["", "   ", "\t"])
def test_a_blank_identifier_does_not_produce_a_config(blank):
    """빈 식별자로 검증기를 만들면 모든 앱의 토큰이 통과한다 — 만들지 않고 뺀다."""
    assert _configs(google=blank) == ()


def test_each_provider_gets_its_own_issuers():
    configs = {config.provider: config for config in _configs(google="g", apple="a")}

    assert configs[IdentityProvider.GOOGLE].issuers == GOOGLE_ISSUERS
    assert configs[IdentityProvider.APPLE].issuers == APPLE_ISSUERS


def test_google_accepts_both_issuer_spellings():
    """Google은 두 표기를 모두 쓴다 — 하나만 받으면 다른 표기로 온 정상 토큰이 거부된다."""
    assert "https://accounts.google.com" in GOOGLE_ISSUERS
    assert "accounts.google.com" in GOOGLE_ISSUERS


def test_the_identifier_becomes_the_audience():
    (config,) = _configs(google="client-id")

    assert config.audience == "client-id"


def test_surrounding_whitespace_is_dropped_from_the_audience():
    """설정 파일에서 줄 끝 공백이 섞여 들어오면 대상이 어느 토큰과도 맞지 않는다."""
    (config,) = _configs(google="  client-id  ")

    assert config.audience == "client-id"


def test_the_address_comes_from_the_caller():
    """주소를 이 모듈이 갖지 않는다 — 가지면 설정을 갈아도 그 값을 쓰는 경로가 남는다."""
    configs = provider_configs(
        google_client_id="g",
        google_jwks_url="http://proxy.internal/google",
        apple_client_id="a",
        apple_jwks_url="http://proxy.internal/apple",
    )

    assert {config.jwks_url for config in configs} == {
        "http://proxy.internal/google",
        "http://proxy.internal/apple",
    }


def test_only_the_configured_provider_appears():
    """한쪽만 채우면 그 제공자만 로그인 대상이 된다 — 나머지는 "조립되지 않은 제공자"다."""
    (config,) = _configs(apple="a")

    assert config.provider is IdentityProvider.APPLE
