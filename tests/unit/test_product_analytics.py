"""제품 분석 전송 — 무엇이 나가고, 실패와 지연이 요청에 닿지 않는지.

바깥 대신 `httpx.MockTransport`를 꽂아 **실제로 나가는 바이트**를 본다. 넘긴 값만 보면 보내는 쪽이
덧붙인 것을 놓친다.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import StreamingResponse

from src.api.deps import (
    build_product_analytics,
    get_ai_search_service,
    get_product_analytics,
    get_token_codec,
)
from src.api.main import app as real_app
from src.api.services.request_analytics import BODY_LIMIT_BYTES, measure_requests
from src.core.ports.token_codec import TokenClaims, TokenKind
from src.core.services.account.profile import ProfileService
from src.core.types.account.models import EligibilityFacts, Preferences
from src.core.types.ai_search import SearchCommand, SearchFilters, SearchHistory
from src.infra import product_analytics_posthog as posthog
from src.infra.product_analytics_posthog import PostHogAnalytics
from src.shared.config import get_settings
from src.shared.config.product_events import IdentityMode, load_product_events
from src.shared.errors.ai_search import AISearchUnavailableError
from tests.unit.test_ai_search import Backend, service

#: 나가면 안 되는 글. 어느 시험이든 이 글이 나간 바이트에 있으면 실패다.
SECRET = "서울 사는 스물셋인데 받을 지원금"


class Wire:
    """나간 요청을 모은다."""

    def __init__(self, answer=lambda request: httpx.Response(200)):
        self.requests: list[httpx.Request] = []
        self._answer = answer

    def analytics(self) -> PostHogAnalytics:
        return PostHogAnalytics(
            "phc_test",
            "https://posthog.invalid/",
            load_product_events(),
            transport=httpx.MockTransport(self._handle),
        )

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._answer(request)

    @property
    def events(self) -> list[dict]:
        return [one for request in self.requests for one in json.loads(request.content)["batch"]]

    @property
    def text(self) -> str:
        return "".join(request.content.decode("utf-8") for request in self.requests)


class Recorder:
    """넘겨받은 이벤트를 선언과 견주며 모은다."""

    def __init__(self):
        self.events: list[tuple[str, dict]] = []
        self._catalog = load_product_events()

    def track(self, event, properties):
        self._catalog.check(event, properties)
        self.events.append((event, dict(properties)))

    def for_person(self, account_id):
        return self

    def close(self):
        pass


class Broken:
    """약속을 어기고 예외를 올리는 구현."""

    def track(self, event, properties):
        raise RuntimeError("분석이 죽었다")

    def for_person(self, account_id):
        return self

    def close(self):
        pass


# --- 켜고 끄기 ---


def test_without_a_key_nothing_is_built(monkeypatch):
    monkeypatch.setenv("POSTHOG_API_KEY", "")
    before = threading.active_count()
    assert build_product_analytics() is None
    assert threading.active_count() == before


@pytest.mark.parametrize("host", ["", "posthog", "ftp://posthog.invalid"])
def test_a_wrong_address_turns_it_off_instead_of_failing(monkeypatch, host):
    monkeypatch.setenv("POSTHOG_API_KEY", "phc_test")
    monkeypatch.setenv("POSTHOG_HOST", host)
    assert build_product_analytics() is None


def test_a_key_turns_it_on(monkeypatch):
    monkeypatch.setenv("POSTHOG_API_KEY", "phc_test")
    built = build_product_analytics()
    assert isinstance(built, PostHogAnalytics)
    built.close()


def test_an_identity_level_without_an_implementation_sends_nothing(monkeypatch):
    """기기 식별자를 받는 경로가 없는데 선언만 바꾸면, 식별자 없이 보내는 대신 꺼진다."""
    monkeypatch.setenv("POSTHOG_API_KEY", "phc_test")
    raised = replace(load_product_events(), identity=IdentityMode.DEVICE)
    monkeypatch.setattr(posthog, "load_product_events", lambda: raised)
    assert build_product_analytics() is None


def test_a_broken_declaration_turns_it_off_instead_of_failing(monkeypatch):
    def broken():
        raise OSError("없다")

    monkeypatch.setenv("POSTHOG_API_KEY", "phc_test")
    monkeypatch.setattr(posthog, "load_product_events", broken)
    assert build_product_analytics() is None


# --- 나가는 것 ---


def test_exactly_the_declared_values_leave():
    wire = Wire()
    analytics = wire.analytics()
    analytics.track("search.empty", {"mode": "plan", "condition_count": 2})
    analytics.track("search.empty", {"mode": "plan", "condition_count": 2})
    analytics.close()

    assert str(wire.requests[0].url) == "https://posthog.invalid/batch/"
    first, second = wire.events
    assert set(first) == {"event", "timestamp", "properties"}
    assert set(first["properties"]) == {
        "mode",
        "condition_count",
        "distinct_id",
        "$process_person_profile",
        "$geoip_disable",
    }
    assert first["properties"]["$process_person_profile"] is False
    assert first["properties"]["distinct_id"] != second["properties"]["distinct_id"]


def test_an_undeclared_event_is_dropped_without_raising():
    wire = Wire()
    analytics = wire.analytics()
    analytics.track("search.empty", {"message": SECRET})
    analytics.track("search.submitted", {"status": SECRET})
    analytics.close()
    assert wire.requests == []


# --- 실패와 지연 ---


def _refuse(request):
    raise httpx.ConnectError("닿지 않는다")


@pytest.mark.parametrize("answer", [_refuse, lambda request: httpx.Response(500)])
def test_a_failed_send_does_not_stop_the_next_one(monkeypatch, answer):
    monkeypatch.setattr(posthog, "BATCH_SIZE", 1)
    wire = Wire(answer)
    analytics = wire.analytics()
    analytics.track("plan.created", {"result_count": 1})
    analytics.track("plan.created", {"result_count": 2})
    analytics.close()
    assert len(wire.requests) == 2, "첫 실패에서 보내는 스레드가 죽었다"


def test_a_stuck_service_delays_neither_the_caller_nor_the_shutdown(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(posthog, "BATCH_SIZE", 1)
    monkeypatch.setattr(posthog, "CLOSE_TIMEOUT_SECONDS", 0.3)
    monkeypatch.setattr(posthog, "QUEUE_LIMIT", 5)

    def stuck(request):
        release.wait(10)
        return httpx.Response(200)

    analytics = Wire(stuck).analytics()
    started = time.monotonic()
    for _ in range(50):
        analytics.track("plan.created", {"result_count": 1})
    assert time.monotonic() - started < 0.3, "대기열이 차면 기다린다"
    analytics.close()
    waited = time.monotonic() - started
    # 스레드를 남기지 않는다 — 시험이 끝난 뒤 로그를 쓰면 pytest가 읽는 출력 파일이 깨지고, 그
    # 뒤의 시험이 전부 실패한다.
    release.set()
    analytics._sender.join(10)
    assert not analytics._sender.is_alive()
    assert waited < 2


# --- API 호출 하나 ---


def _api(analytics) -> TestClient:
    app = FastAPI()
    app.add_middleware(BaseHTTPMiddleware, dispatch=measure_requests)
    app.state.analytics = analytics

    @app.get("/things/{thing_id}")
    def thing(thing_id: str) -> dict:
        return {"secret": SECRET}

    @app.post("/boom")
    def boom() -> None:
        raise RuntimeError(SECRET)

    @app.get("/lost")
    def lost() -> None:
        error = RuntimeError("끊겼다")
        error.connection_invalidated = True
        raise error

    @app.get("/health")
    def health() -> dict:
        return {}

    return TestClient(app, raise_server_exceptions=False)


def test_a_call_leaves_the_route_template_and_no_content():
    wire = Wire()
    analytics = wire.analytics()
    client = _api(analytics)
    client.get(f"/things/{SECRET}", params={"q": SECRET}, headers={"Cookie": "s=letmein"})
    client.post("/boom", json={"message": SECRET})
    client.get(f"/nowhere/{SECRET}")
    analytics.close()

    seen = [one["properties"] for one in wire.events]
    assert [(p["route"], p["method"], p["status_code"]) for p in seen] == [
        ("/things/{thing_id}", "GET", 200),
        ("/boom", "POST", 500),
        ("unmatched", "GET", 404),
    ]
    assert all(p["latency_ms"] >= 0 for p in seen)
    for hidden in (SECRET, json.dumps(SECRET)[1:-1], "letmein"):
        assert hidden not in wire.text


def test_a_lost_connection_is_counted_with_the_code_the_caller_gets():
    recorder = Recorder()
    _api(recorder).get("/lost")
    assert recorder.events[0][1]["status_code"] == 503


def test_health_and_preflight_are_not_counted():
    recorder = Recorder()
    client = _api(recorder)
    client.get("/health")
    client.options("/things/1")
    assert recorder.events == []


@pytest.mark.parametrize("analytics", [None, Broken()])
def test_the_response_is_the_same_without_or_with_a_broken_sender(analytics):
    response = _api(analytics).get("/things/1")
    assert (response.status_code, response.json()) == (200, {"secret": SECRET})


def test_the_real_app_reports_full_route_templates(client):
    """라우터에 접두사가 붙은 실제 앱에서도 틀이 온전한지 본다."""
    recorder = Recorder()
    real_app.state.analytics = recorder
    client.get("/activities/0123456789abcdef01234567")
    client.get("/health")
    assert [event[1]["route"] for event in recorder.events] == ["/activities/{activity_id}"]


def test_without_keys_the_real_app_builds_neither(client):
    assert real_app.state.analytics is None
    assert real_app.state.errors is None


# --- 검색 이벤트 ---


def _search(backend, command, analytics) -> None:
    asyncio.run(service(backend, analytics=analytics).search(command))


def test_an_anonymous_search_is_described_without_its_text():
    wire = Wire()
    analytics = wire.analytics()
    command = SearchCommand(
        SECRET,
        history=[SearchHistory("user", SECRET)],
        filters=SearchFilters(deadline_before="2099-12-30", category="contest"),
    )
    _search(Backend("plan"), command, analytics)
    analytics.close()

    names = [one["event"] for one in wire.events]
    assert names == ["search.submitted", "search.refined", "plan.created"]
    submitted = wire.events[0]["properties"]
    assert (submitted["status"], submitted["mode"], submitted["result_count"]) == ("ok", "plan", 2)
    assert submitted["condition_count"] >= 2
    decoded = json.dumps(wire.events, ensure_ascii=False)
    for hidden in (SECRET, "2099-12-30", "contest", "데이터"):
        assert hidden not in decoded


def test_an_empty_result_is_its_own_event():
    recorder, backend = Recorder(), Backend()
    backend.candidates = []
    _search(backend, SearchCommand("추천"), recorder)
    assert [name for name, _ in recorder.events] == ["search.submitted", "search.empty"]


def test_a_comparison_is_its_own_event():
    recorder = Recorder()
    _search(Backend("compare"), SearchCommand("비교"), recorder)
    assert [name for name, _ in recorder.events] == ["search.submitted", "compare.started"]


def test_a_failed_search_is_counted_as_failed():
    recorder, backend = Recorder(), Backend()
    backend.fail = True
    with pytest.raises(AISearchUnavailableError):
        _search(backend, SearchCommand("추천"), recorder)
    assert recorder.events == [
        ("search.submitted", {"status": "failed", "condition_count": 0, "search_text": "추천"})
    ]


def test_a_cancelled_search_is_counted_as_cancelled():
    recorder, backend = Recorder(), Backend()

    async def forever(command, as_of):
        await asyncio.sleep(60)

    backend.interpret = forever

    async def leave():
        task = asyncio.create_task(
            service(backend, analytics=recorder).search(SearchCommand("추천"))
        )
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(leave())
    assert recorder.events == [
        ("search.submitted", {"status": "cancelled", "condition_count": 0, "search_text": "추천"})
    ]


def test_a_broken_sender_does_not_break_the_search():
    result = asyncio.run(service(Backend(), analytics=Broken()).search(SearchCommand("추천")))
    assert result.status == "ok"
    backend = Backend()
    backend.fail = True
    with pytest.raises(AISearchUnavailableError):
        _search(backend, SearchCommand("추천"), Broken())


def test_the_request_path_hands_the_sender_to_the_search(client, monkeypatch):
    """조립이 수단을 넘기는지 본다 — 빠뜨려도 검색은 그대로 돌아 아무것도 실패하지 않는다."""
    monkeypatch.setenv("AI_SEARCH_ENABLED", "true")
    get_settings.cache_clear()
    recorder = Recorder()
    app = FastAPI()
    app.state.analytics = recorder
    seen = []

    @app.get("/probe")
    def probe(analytics=Depends(get_product_analytics)) -> None:
        seen.append(analytics)

    TestClient(app).get("/probe")
    assert seen == [recorder]
    from src.infra import db as db_module

    assert get_ai_search_service(db_module.get_db(), recorder).analytics is recorder


# --- 로그인한 사람 ---

ACCOUNT = "acc-7f3a"


def _signed(account_id: str = ACCOUNT, kind: TokenKind = TokenKind.ACCESS) -> dict[str, str]:
    token = get_token_codec().sign(
        TokenClaims(account_id=account_id, session_id="s1", kind=kind),
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def signing(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "test-secret-that-is-long-enough-for-hs256")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _echo_api(analytics) -> TestClient:
    client = _api(analytics)
    app = client.app

    @app.post("/echo")
    def echo(payload: dict) -> dict:
        return {"received": payload, "access_token": "letmein"}

    @app.post("/auth/refresh")
    def refresh(payload: dict) -> dict:
        return {"value": "letmein"}

    @app.get("/stream")
    def stream() -> StreamingResponse:
        return StreamingResponse(iter(["data: letmein\n\n"]), media_type="text/event-stream")

    @app.get("/large")
    def large() -> dict:
        return {"rows": ["letmein"] * BODY_LIMIT_BYTES}

    return client


def test_a_signed_in_call_belongs_to_the_account_and_carries_masked_bodies(signing):
    wire = Wire()
    analytics = wire.analytics()
    sent = {
        "message": "월세 지원 알려줘 010-1234-5678 990101-1234567 me@example.com",
        "password": "letmein",
        "nested": [{"refreshToken": "letmein", "count": 3}],
    }
    response = _echo_api(analytics).post("/echo", json=sent, headers=_signed())
    analytics.close()

    assert response.json() == {"received": sent, "access_token": "letmein"}, "응답이 바뀌었다"
    (event,) = wire.events
    seen = event["properties"]
    assert (seen["distinct_id"], seen["$process_person_profile"]) == (ACCOUNT, True)
    assert "월세 지원 알려줘" in seen["request_body"]["message"]
    assert seen["request_body"]["nested"] == [{"refreshToken": "***REDACTED***", "count": 3}]
    assert seen["response_body"]["received"]["password"] == "***REDACTED***"
    for hidden in ("letmein", "010-1234-5678", "990101-1234567", "me@example.com"):
        assert hidden not in wire.text


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer broken"}])
def test_a_call_without_a_valid_login_carries_no_body_and_no_person(signing, headers):
    wire = Wire()
    analytics = wire.analytics()
    _echo_api(analytics).post("/echo", json={"message": SECRET}, headers=headers)
    analytics.close()

    (event,) = wire.events
    assert set(event["properties"]) == {
        "route",
        "method",
        "status_code",
        "latency_ms",
        "distinct_id",
        "$process_person_profile",
        "$geoip_disable",
    }
    assert event["properties"]["$process_person_profile"] is False


def test_a_refresh_token_does_not_name_the_person(signing):
    wire = Wire()
    analytics = wire.analytics()
    _echo_api(analytics).get("/things/1", headers=_signed(kind=TokenKind.REFRESH))
    analytics.close()
    assert ACCOUNT not in wire.text


def test_credentials_streams_and_large_bodies_never_leave(signing):
    wire = Wire()
    analytics = wire.analytics()
    client = _echo_api(analytics)
    client.post("/auth/refresh", json={"code": "letmein"}, headers=_signed())
    assert client.get("/stream", headers=_signed()).text == "data: letmein\n\n"
    assert len(client.get("/large", headers=_signed()).json()["rows"]) == BODY_LIMIT_BYTES
    client.post("/echo", json={"rows": ["letmein"] * BODY_LIMIT_BYTES}, headers=_signed())
    analytics.close()

    refresh, stream, large, echo = [one["properties"] for one in wire.events]
    assert refresh["request_body"] is None and refresh["response_body"] is None
    assert stream["response_body"] is None
    assert large["response_body"]["truncated"] is True
    assert large["response_body"]["size_bytes"] > BODY_LIMIT_BYTES
    assert echo["request_body"]["truncated"] is True
    assert "letmein" not in wire.text


def test_a_signed_in_search_carries_the_question(signing):
    """검색어는 로그인한 사람의 것만 나간다. 익명 검색은 위의 시험이 막는다."""
    wire = Wire()
    analytics = wire.analytics()
    _search(Backend(), SearchCommand("부산 월세 지원"), analytics.for_person(ACCOUNT))
    analytics.close()

    seen = wire.events[0]["properties"]
    assert (seen["distinct_id"], seen["search_text"]) == (ACCOUNT, "부산 월세 지원")


def test_a_saved_profile_becomes_the_traits_of_the_person():
    wire = Wire()
    analytics = wire.analytics()
    accounts = AsyncMock()
    accounts.get_profile.return_value = None
    profiles = ProfileService(
        accounts=accounts,
        now=lambda: datetime.now(UTC),
        new_id=lambda: "p1",
        analytics=analytics.for_person(ACCOUNT),
    )
    facts = EligibilityFacts(residence_regions=["BUSAN"])
    asyncio.run(profiles.save(ACCOUNT, eligibility_facts=facts, preferences=Preferences()))
    asyncio.run(profiles.delete(ACCOUNT))
    analytics.close()

    saved, deleted = [one["properties"]["$set"] for one in wire.events]
    assert saved["residence_regions"] == ["BUSAN"] and saved["age_band"] is None
    assert saved.keys() == deleted.keys() and set(deleted.values()) == {None}


def test_an_identity_level_of_none_keeps_everyone_anonymous():
    wire = Wire()
    analytics = wire.analytics()
    analytics._catalog = replace(load_product_events(), identity=IdentityMode.NONE)
    analytics.for_person(ACCOUNT).track("search.submitted", {"status": "ok", "search_text": SECRET})
    analytics.close()
    assert ACCOUNT not in wire.text and "search_text" not in wire.text


def test_the_search_route_receives_the_sender_bound_to_the_person(signing):
    seen = []

    class Bound(Recorder):
        def for_person(self, account_id):
            seen.append(account_id)
            return self

    app = _api(Bound()).app

    @app.get("/probe")
    def probe(analytics=Depends(get_product_analytics)) -> dict:
        return {}

    TestClient(app).get("/probe", headers=_signed())
    assert seen and set(seen) == {ACCOUNT}
