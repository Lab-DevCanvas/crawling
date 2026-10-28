"""
교차 출처 설정이 **쿠키와 함께 쓸 수 있는 조합인지** 고정한다.

왜 필요한가: 자격증명(쿠키)을 실은 요청에 서버가 `Access-Control-Allow-Origin: *`로 답하면
브라우저는 **그 응답을 통째로 버린다.** 401도 아니고 네트워크 오류로 끝나며, 서버 로그에는
정상 처리로 남는다 — 그래서 원인을 찾기 가장 어려운 부류다.

감사에서 이 조합이 실제로 성립했다: SDK는 `credentials: "include"`로 보내는데 서버는 `*`에
자격증명 불허로 답하고 있었다. 그 상태로는 **쿠키 경로가 교차 출처에서 아예 동작하지 않는다.**
"""

from __future__ import annotations

import importlib

import pytest


def _cors_options(monkeypatch, origins: str) -> dict:
    """그 설정으로 앱을 다시 조립하고, 붙은 CORS 설정을 읽는다."""
    from starlette.middleware.cors import CORSMiddleware

    monkeypatch.setenv("CORS_ALLOW_ORIGINS", origins)

    from src.shared.config import get_settings

    get_settings.cache_clear()

    import src.api.main as main

    importlib.reload(main)
    for middleware in main.app.user_middleware:
        if middleware.cls is CORSMiddleware:
            return dict(middleware.kwargs)
    raise AssertionError("CORS 설정을 찾지 못했다 — 이 확인이 공회전한다")


@pytest.fixture(autouse=True)
def _restore_app():
    """다른 확인들이 쓰는 앱을 원래 설정으로 되돌린다."""
    yield
    from src.shared.config import get_settings

    get_settings.cache_clear()
    import src.api.main as main

    importlib.reload(main)


def test_a_wildcard_origin_never_allows_credentials(monkeypatch):
    """브라우저가 **그 응답을 버린다** — 그 조합으로는 쿠키가 교차 출처로 흐를 수 없다."""
    options = _cors_options(monkeypatch, '["*"]')

    assert options["allow_origins"] == ["*"]
    assert options.get("allow_credentials") is False


def test_an_explicit_origin_allows_credentials(monkeypatch):
    """명시하면 쿠키가 흐를 수 있어야 한다 — 아니면 쿠키 경로를 켤 방법이 없다."""
    options = _cors_options(monkeypatch, '["https://front.example"]')

    assert options["allow_origins"] == ["https://front.example"]
    assert options.get("allow_credentials") is True


def test_the_two_settings_never_contradict(monkeypatch):
    """`*`와 자격증명이 **함께** 켜지는 조합이 만들어질 수 없어야 한다."""
    for origins in ('["*"]', '["https://a.example"]', '["https://a.example","*"]'):
        options = _cors_options(monkeypatch, origins)

        if "*" in options["allow_origins"]:
            assert options.get("allow_credentials") is False, (
                f"`*`인데 자격증명을 허용한다: {origins} — 브라우저가 응답을 버린다"
            )
