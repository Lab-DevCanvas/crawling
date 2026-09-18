"""
src/collectors/http.py — 공통 요청 정책과 HTTP 래퍼 테스트.

역할/범위: 실제 네트워크 호출 없이(httpx.get/post를 가짜로 대체) 두 가지만 검증한다.
1. `request_policy()`가 설정 기본값과 소스별 override를 정확히 합치는지.
2. `get()`/`post()`가 호출자가 타임아웃을 적어 넣지 않아도 소스 정책의 타임아웃을 붙이는지 —
   타임아웃이 다시 각 collector에 인라인 리터럴로 흩어지지 않게 막는 회귀 테스트다.
"""

import httpx
import pytest

from src.collectors import http as collector_http
from src.shared.config import get_settings


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_request_policy_uses_settings_defaults_for_unlisted_source():
    policy = collector_http.request_policy("linkareer")
    settings = get_settings()

    assert policy.timeout_seconds == settings.collector_http_timeout_seconds
    assert policy.retry_count == settings.collector_request_retry_count
    assert policy.retry_delay_seconds == settings.collector_request_retry_delay_seconds
    assert policy.interval_seconds == settings.collector_request_interval_seconds


def test_request_policy_applies_source_override():
    """소스별로 값이 다른 부분(온통청년의 긴 타임아웃/넓은 간격)이 하나로 뭉개지지 않아야 한다."""
    youthcenter = collector_http.request_policy("youthcenter")
    default = collector_http.request_policy("linkareer")

    assert youthcenter.timeout_seconds == 30.0
    assert youthcenter.interval_seconds == 0.5
    assert youthcenter.retry_count == 2
    assert youthcenter.timeout_seconds != default.timeout_seconds


def test_request_policy_reads_env_override(monkeypatch):
    monkeypatch.setenv("COLLECTOR_HTTP_TIMEOUT_SECONDS", "7.5")
    get_settings.cache_clear()

    assert collector_http.request_policy("linkareer").timeout_seconds == 7.5


def test_get_fills_timeout_from_policy(monkeypatch):
    captured: dict = {}

    def fake_get(url, **kwargs):
        captured.update({"url": url, **kwargs})
        return httpx.Response(200, text="ok")

    monkeypatch.setattr(httpx, "get", fake_get)

    collector_http.get("https://example.com", source="jobkorea", headers={"A": "b"})

    assert captured["timeout"] == 20.0  # jobkorea override
    assert captured["headers"] == {"A": "b"}


def test_post_fills_timeout_from_policy(monkeypatch):
    captured: dict = {}

    def fake_post(url, **kwargs):
        captured.update({"url": url, **kwargs})
        return httpx.Response(200, text="ok")

    monkeypatch.setattr(httpx, "post", fake_post)

    collector_http.post("https://example.com", source="allcon", data={"x": "1"})

    assert captured["timeout"] == get_settings().collector_http_timeout_seconds


def test_explicit_timeout_wins_over_policy(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr(httpx, "get", lambda url, **kw: captured.update(kw) or httpx.Response(200))

    collector_http.get("https://example.com", source="jobkorea", timeout=1)

    assert captured["timeout"] == 1


def test_headers_define_user_agent_once():
    """UA 문자열 정의는 이 모듈 하나뿐이어야 한다 — 헤더 복붙이 되살아나면 여기서 걸린다."""
    assert collector_http.DEFAULT_HEADERS["User-Agent"] == collector_http.BROWSER_USER_AGENT
    assert collector_http.CALENDAR_HTML_HEADERS["User-Agent"] == collector_http.CHROME_USER_AGENT
    assert collector_http.CALENDAR_JSON_HEADERS["User-Agent"] == collector_http.CHROME_USER_AGENT
