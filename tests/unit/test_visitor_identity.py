"""같은 사람에게 같은 번호가 가는지 — 실제 미들웨어를 거쳐 나간 이벤트와 쿠키로 본다."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from src.api.auth.cookies import attach_tokens, clear_tokens, clear_visitor
from src.api.auth.transport import ACCESS_COOKIE, REFRESH_COOKIE, VISITOR_COOKIE
from src.api.deps import get_token_codec
from src.api.services import visitor_identity
from src.api.services.request_analytics import absorb_conversations, measure_requests
from src.api.services.visitor_identity import Claims, NewcomerNumbers
from src.core.ports.token_codec import TokenClaims, TokenKind
from src.shared.config import get_settings
from src.shared.config.product_events import IdentityMode, load_product_events
from tests.unit.test_product_analytics import Wire

#: 실제 계정 번호와 같은 모양이다(줄표가 없다).
ACCOUNT, OTHER = uuid4().hex, uuid4().hex
PHONE = "Mozilla/5.0 (iPhone) Safari/605"


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "test-secret-that-is-long-enough-for-hs256")
    get_settings.cache_clear()
    clock = Clock()
    monkeypatch.setattr(visitor_identity, "_newcomers", NewcomerNumbers(clock))
    monkeypatch.setattr(visitor_identity, "_claims", Claims())
    yield clock
    get_settings.cache_clear()


def _token(account: str, kind: TokenKind = TokenKind.ACCESS, minutes: int = 5) -> str:
    return get_token_codec().sign(
        TokenClaims(account_id=account, session_id="s1", kind=kind),
        expires_at=datetime.now(UTC) + timedelta(minutes=minutes),
    )


class Site:
    """이 서버와 그것을 쓰는 브라우저들."""

    def __init__(self) -> None:
        self.wire = Wire()
        self.analytics = self.wire.analytics()
        self.app = FastAPI()
        self.app.state.analytics = self.analytics
        self.app.add_middleware(BaseHTTPMiddleware, dispatch=measure_requests)

        @self.app.get("/page")
        def page() -> dict:
            return {}

        @self.app.get("/shared")
        def shared(response: Response) -> dict:
            response.headers["Cache-Control"] = "public, max-age=60"
            return {}

        @self.app.post("/login/{account}")
        def log_in(account: str, response: Response) -> dict:
            later = datetime.now(UTC) + timedelta(minutes=5)
            attach_tokens(
                response,
                access_token=_token(account),
                refresh_token=_token(account, TokenKind.REFRESH),
                access_expires_at=later,
                refresh_expires_at=later,
                cross_site=False,
            )
            return {}

        @self.app.post("/logout")
        def log_out(response: Response) -> dict:
            clear_tokens(response, cross_site=False)
            return {}

        @self.app.delete("/me")
        def leave(response: Response) -> dict:
            clear_tokens(response, cross_site=False)
            clear_visitor(response, cross_site=False)
            return {}

        @self.app.post("/ai/search")
        def search(payload: dict) -> dict:
            return {"echo": payload["message"]}

        @self.app.put("/workspace")
        def save(payload: dict, request: Request) -> dict:
            absorb_conversations(request, payload["ids"])
            return {}

    def browser(self, address: str = "203.0.113.7", agent: str = PHONE, **headers) -> TestClient:
        return TestClient(
            self.app, headers={"User-Agent": agent, "X-Forwarded-For": address, **headers}
        )

    def seen(self) -> list[dict]:
        self.analytics.close()
        return self.wire.events


def _numbers(events: list[dict]) -> list[str]:
    return [one["properties"]["distinct_id"] for one in events if one["event"] == "api.request"]


def _sources(events: list[dict]) -> list[str]:
    return [one["properties"]["known_by"] for one in events if one["event"] == "api.request"]


def _merges(events: list[dict]) -> list[tuple[str, str]]:
    return [
        (one["properties"]["$anon_distinct_id"], one["properties"]["distinct_id"])
        for one in events
        if one["event"] == "$identify"
    ]


def test_the_same_browser_keeps_its_number_even_when_the_address_changes(clock):
    site = Site()
    browser = site.browser()
    browser.get("/page")
    clock.now = 9999
    browser.get("/page", headers={"X-Forwarded-For": "198.51.100.20"})
    assert len(set(_numbers(site.seen()))) == 1


def test_two_people_on_the_same_network_are_two(clock):
    site = Site()
    first, second = site.browser(), site.browser()
    first.get("/page")
    clock.now = 61
    second.get("/page")
    first.get("/page")
    a, b, c = _numbers(site.seen())
    assert a == c != b


def test_requests_opened_together_before_the_cookie_arrives_are_one(clock):
    site = Site()
    for _ in range(3):
        site.browser().get("/page")
    assert len(set(_numbers(site.seen()))) == 1


def test_a_browser_that_keeps_no_cookie_settles_on_one_number(clock):
    site = Site()
    site.browser().get("/page")
    for clock.now in (100, 5000, 900_000):
        site.browser().get("/page")
    site.browser(address="198.51.100.20").get("/page")
    events = site.seen()
    numbers = _numbers(events)
    assert len(set(numbers[1:4])) == 1 and numbers[4] != numbers[1]
    assert _sources(events)[1:4] == ["network"] * 3
    assert "203.0.113.7" not in site.wire.text


def test_only_the_address_our_own_proxy_wrote_counts(clock):
    site = Site()
    site.browser().get("/page")
    clock.now = 100
    site.browser().get("/page")
    site.browser(address="1.2.3.4, 203.0.113.7").get("/page")
    numbers = _numbers(site.seen())
    assert numbers[1] == numbers[2]


def test_login_logout_and_return_are_one_person(clock):
    site = Site()
    browser = site.browser()
    browser.get("/page")
    browser.post(f"/login/{ACCOUNT}")
    browser.get("/page")
    browser.get("/page")
    browser.post("/logout")
    browser.get("/page")
    events = site.seen()
    before, login, *after = _numbers(events)
    assert before == login != ACCOUNT
    assert set(after) == {ACCOUNT}
    assert _merges(events) == [(before, ACCOUNT)], "로그인 전의 행동을 한 번만 합친다"


def test_an_expired_access_token_does_not_lose_the_person(clock):
    site = Site()
    browser = site.browser()
    browser.cookies.set(ACCESS_COOKIE, _token(ACCOUNT, minutes=-5))
    browser.cookies.set(REFRESH_COOKIE, _token(ACCOUNT, TokenKind.REFRESH))
    browser.post("/ai/search", json={"message": "비밀 질문"})
    events = site.seen()
    assert _numbers(events) == [ACCOUNT]
    assert "비밀 질문" not in site.wire.text, "접근 토큰을 확인하지 못한 요청의 본문은 읽지 않는다"


def test_two_accounts_on_one_browser_are_never_merged(clock):
    site = Site()
    browser = site.browser()
    browser.post(f"/login/{ACCOUNT}")
    browser.get("/page")
    browser.post("/logout")
    browser.post(f"/login/{OTHER}")
    browser.get("/page")
    events = site.seen()
    assert _numbers(events)[-1] == OTHER
    assert all(ACCOUNT not in earlier for earlier, _ in _merges(events))
    assert [account for _, account in _merges(events)] == [ACCOUNT]


def test_leaving_the_service_ends_the_number(clock):
    site = Site()
    browser = site.browser()
    browser.post(f"/login/{ACCOUNT}")
    browser.delete("/me")
    assert VISITOR_COOKIE not in browser.cookies
    browser.get("/page")
    assert _numbers(site.seen())[-1] != ACCOUNT


def test_a_search_is_joined_to_the_account_when_the_conversation_is_saved(clock):
    """검색을 받는 기계에는 계정도 주소도 오지 않는다."""
    conversation = str(uuid4())
    site = Site()
    server = TestClient(site.app, headers={"User-Agent": PHONE})
    for _ in range(2):
        server.post("/ai/search", json={"message": "월세", "conversation_id": conversation})
    owner = {"Authorization": f"Bearer {_token(ACCOUNT)}"}
    for _ in range(2):
        server.put("/workspace", json={"ids": [conversation, "not-a-number"]}, headers=owner)
    events = site.seen()
    assert _numbers(events) == [conversation] * 2 + [ACCOUNT] * 2
    assert _sources(events) == ["conversation"] * 2 + ["account"] * 2
    assert _merges(events) == [(conversation, ACCOUNT)]


@pytest.mark.parametrize(
    ("agent", "headers"),
    [("node", {}), ("python-httpx/0.28", {}), (PHONE, {"Sec-GPC": "1"}), (PHONE, {"DNT": "1"})],
)
def test_programs_and_people_who_refuse_get_no_number(clock, agent, headers):
    site = Site()
    browser = site.browser(agent=agent, **headers)
    browser.get("/page")
    browser.get("/page")
    assert VISITOR_COOKIE not in browser.cookies
    events = site.seen()
    assert len(set(_numbers(events))) == 2 and _sources(events) == ["none"] * 2


def test_a_shared_response_never_carries_a_number(clock):
    browser = Site().browser()
    browser.get("/shared")
    assert VISITOR_COOKIE not in browser.cookies


def test_a_made_up_cookie_is_not_written_down(clock):
    site = Site()
    site.browser(Cookie=f"{VISITOR_COOKIE}=admin@example.com").get("/page")
    site.seen()
    assert "admin" not in site.wire.text


def test_newcomers_are_forgotten_at_the_limit(monkeypatch):
    monkeypatch.setattr(visitor_identity, "RECENT_LIMIT", 1)
    numbers = NewcomerNumbers(Clock())
    first = numbers.number("a")
    numbers.number("b")
    assert numbers.number("a") != first


def test_the_device_level_neither_sends_nor_stores_the_account(clock):
    site = Site()
    catalog = replace(load_product_events(), identity=IdentityMode.DEVICE)
    site.app.state.analytics = site.analytics = site.wire.analytics(catalog)
    browser = site.browser(**{"X-POSTHOG-DISTINCT-ID": str(uuid4())})
    browser.post(f"/login/{ACCOUNT}")
    browser.get("/page")
    browser.cookies.delete(ACCESS_COOKIE)
    browser.get("/page")
    site.seen()
    assert ACCOUNT not in site.wire.text and VISITOR_COOKIE not in browser.cookies


def test_a_number_already_joined_to_an_account_is_not_given_out_again(clock):
    """탈퇴하고 곧바로 다른 계정으로 들어와도 앞 계정에 합친 번호를 쓰지 않는다."""
    site = Site()
    browser = site.browser()
    browser.get("/page")
    browser.post(f"/login/{ACCOUNT}")
    browser.get("/page")
    browser.delete("/me")
    browser.get("/page")
    browser.post(f"/login/{OTHER}")
    browser.get("/page")
    merges = _merges(site.seen())
    assert [account for _, account in merges] == [ACCOUNT, OTHER]
    assert merges[0][0] != merges[1][0]


def test_two_people_who_share_a_first_number_are_not_merged(clock):
    site = Site()
    first, second = site.browser(), site.browser()
    first.get("/page")
    second.get("/page")
    for browser, account in ((first, ACCOUNT), (second, OTHER)):
        browser.post(f"/login/{account}")
        browser.get("/page")
    events = site.seen()
    merges = _merges(events)
    assert [account for _, account in merges] == [ACCOUNT, OTHER]
    assert merges[0][0] != merges[1][0], "같은 번호를 두 계정에 합쳤다"
    assert _numbers(events)[-1] == OTHER


def test_refusing_later_joins_nothing(clock):
    site = Site()
    browser = site.browser()
    browser.get("/page")
    browser.headers["Sec-GPC"] = "1"
    browser.post(f"/login/{ACCOUNT}")
    browser.get("/page")
    browser.put("/workspace", json={"ids": [str(uuid4())]})
    assert _merges(site.seen()) == []


@pytest.mark.parametrize("mark", ["", "a."])
def test_a_forged_cookie_cannot_pull_in_someone_else(clock, mark):
    site = Site()
    for value in (OTHER, str(uuid4())):
        browser = site.browser(
            Cookie=f"{VISITOR_COOKIE}={mark}{value}.{'0' * 32}",
            Authorization=f"Bearer {_token(ACCOUNT)}",
        )
        browser.get("/page")
    assert _merges(site.seen()) == [] and OTHER not in site.wire.text


def test_someone_elses_account_number_is_refused_everywhere(clock):
    site = Site()
    owner = site.browser(Authorization=f"Bearer {_token(ACCOUNT)}")
    owner.put("/workspace", json={"ids": [OTHER]})
    site.browser(**{"X-POSTHOG-DISTINCT-ID": OTHER}).get("/page")
    site.seen()
    assert all(OTHER not in (a, b) for a, b in _merges(site.wire.events))
    assert OTHER not in _numbers(site.wire.events)


def test_a_conversation_belongs_to_the_first_account_that_saves_it(clock):
    site, conversation = Site(), str(uuid4())
    for account in (ACCOUNT, OTHER):
        owner = site.browser(Authorization=f"Bearer {_token(account)}")
        owner.put("/workspace", json={"ids": [conversation]})
    assert _merges(site.seen()) == [(conversation, ACCOUNT)]


def test_a_later_visitor_on_a_known_network_gets_a_cookie(clock):
    site = Site()
    site.browser().get("/page")
    clock.now = 100
    late = site.browser()
    late.get("/page")
    late.get("/page")
    late.get("/page", headers={"X-Forwarded-For": "198.51.100.20"})
    events = site.seen()
    assert _sources(events)[1:] == ["network", "cookie", "cookie"]
    assert _numbers(events)[2] == _numbers(events)[3]


@pytest.mark.parametrize("headers", [{"Sec-GPC": "1"}, {"DNT": "1"}, {"User-Agent": "Googlebot/2"}])
def test_a_conversation_is_not_a_way_around_refusing(clock, headers):
    site = Site()
    body = {"message": "월세", "conversation_id": str(uuid4())}
    TestClient(site.app, headers={"User-Agent": PHONE, **headers}).post("/ai/search", json=body)
    assert _sources(site.seen()) == ["none"]


def test_a_refresh_only_visit_keeps_the_earlier_number_for_the_merge(clock):
    site = Site()
    browser = site.browser()
    browser.get("/page")
    browser.cookies.set(REFRESH_COOKIE, _token(ACCOUNT, TokenKind.REFRESH))
    browser.get("/page")
    browser.get("/page", headers={"Authorization": f"Bearer {_token(ACCOUNT)}"})
    events = site.seen()
    assert _merges(events) == [(_numbers(events)[0], ACCOUNT)]


def test_a_deeply_nested_body_does_not_break_the_request(clock):
    server = TestClient(Site().app, headers={"User-Agent": PHONE}, raise_server_exceptions=False)
    answer = server.post(
        "/ai/search", content="[" * 30_000, headers={"Content-Type": "application/json"}
    )
    assert answer.status_code < 500


@pytest.mark.parametrize("broken", ["_fingerprint", "refuses_tracking"])
def test_a_failure_to_identify_does_not_break_the_request(clock, monkeypatch, broken):
    monkeypatch.setattr(visitor_identity, broken, lambda _request: 1 / 0)
    assert Site().browser().get("/page").status_code == 200


def test_a_failure_to_plant_the_cookie_does_not_break_the_response(clock, monkeypatch):
    monkeypatch.setattr("src.api.auth.cookies.attach_visitor", lambda *_a, **_k: 1 / 0)
    assert Site().browser().get("/page").status_code == 200


def test_a_stranger_holding_a_joined_number_gets_a_new_one(clock):
    """같은 망에서 함께 처음 와 번호가 같았던 사람은 앞 사람의 계정으로 세지 않는다."""
    site = Site()
    member, stranger = site.browser(), site.browser()
    member.get("/page")
    stranger.get("/page")
    member.post(f"/login/{ACCOUNT}")
    member.get("/page")
    clock.now = 90_000
    for _ in range(3):
        stranger.get("/page")
    joined, *_, second, third = _numbers(site.seen())
    assert second == third != joined
