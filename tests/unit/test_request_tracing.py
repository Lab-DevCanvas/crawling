"""요청 시간 추적 — 표본만 나가고, 고른 칸만 나가고, 오류와 같은 추적 식별자로 이어지는지.

오류 추적 시험과 같은 전송 대역(`Envelopes`)으로 **실제로 나가는 봉투**를 본다.
"""

from __future__ import annotations

import random
import uuid
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from src.api.middleware.correlation import CorrelationIdMiddleware
from src.api.services.request_analytics import measure_requests
from src.api.services.request_tracing import trace_requests
from src.infra.error_tracking_sentry import sentry_trace_id
from src.shared.observability import trail
from src.shared.observability.trail import Step
from tests.unit.test_error_tracking import Envelopes, _tracker

TRACE = str(uuid.uuid4())


def _record(tracker, **changes) -> bool:
    values = {
        "route": "/activities/{activity_id}",
        "method": "GET",
        "status": 200,
        "started_at": 1_700_000_000.0,
        "finished_at": 1_700_000_000.25,
        "trace_id": TRACE,
        "tags": {"machine": "taco-crawling-vm"},
        **changes,
    }
    return tracker.record_request(**values)


def test_a_sampled_request_leaves_only_the_chosen_fields():
    wire = Envelopes()
    tracker = _tracker(wire, traces_sample_rate=1.0)

    assert _record(tracker, tags={"machine": "m", "visitor": "acc-1"}) is True
    tracker.close()

    (event,) = wire.events
    assert event["type"] == "transaction"
    assert event["transaction"] == "GET /activities/{activity_id}"
    assert event["contexts"]["trace"]["trace_id"] == uuid.UUID(TRACE).hex
    assert event["contexts"]["trace"]["op"] == "http.server"
    assert event["tags"]["http.status_code"] == "200"
    assert event["tags"]["trace_id"] == TRACE
    # 사람은 계정 식별자로만 — 태그가 아니라 사용자 칸에 간다(화면이 "영향받은 사람"을 센다).
    assert event["user"] == {"id": "acc-1"}
    assert "visitor" not in event["tags"]
    # 요청 주소·질의·본문은 만들지 않았으므로 칸 자체가 없다.
    assert "request" not in event


def test_the_rate_decides_how_many_leave():
    wire = Envelopes()
    tracker = _tracker(wire, traces_sample_rate=0.1, chance=random.Random(7))

    sent = sum(_record(tracker) for _ in range(1000))

    assert 60 <= sent <= 140


def test_a_zero_rate_sends_nothing():
    wire = Envelopes()
    tracker = _tracker(wire, traces_sample_rate=0.0)

    assert _record(tracker) is False
    tracker.close()
    assert wire.events == []


def test_an_error_carries_the_same_trace_as_its_request():
    wire = Envelopes()
    tracker = _tracker(wire, traces_sample_rate=1.0)

    try:
        raise RuntimeError("부서졌다")
    except RuntimeError as error:
        tracker.capture(error, trace_id=TRACE, tags={"route": "/x", "visitor": "acc-9"})
    _record(tracker)
    tracker.close()

    error_event, request_event = wire.events
    assert (
        error_event["contexts"]["trace"]["trace_id"]
        == request_event["contexts"]["trace"]["trace_id"]
    )
    assert error_event["user"] == {"id": "acc-9"}
    assert "visitor" not in error_event["tags"]


def test_a_run_identifier_maps_to_a_stable_sentry_trace():
    assert sentry_trace_id("collect_sources:scheduled__2026") == sentry_trace_id(
        "collect_sources:scheduled__2026"
    )
    assert len(sentry_trace_id("아무 글자")) == 32


class _Tracer:
    def __init__(self):
        self.calls: list[dict] = []

    def record_request(self, **values):
        self.calls.append(values)
        return True


def _app(tracer, analytics=None) -> FastAPI:
    app = FastAPI()
    app.state.tracer = tracer
    app.state.analytics = analytics
    app.state.machine_role = "taco-crawling-vm"

    @app.get("/items/{item_id}")
    def item(item_id: str) -> dict[str, str]:
        return {"id": item_id}

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/boom")
    def boom() -> dict[str, str]:
        raise RuntimeError("터졌다")

    @app.get("/steps")
    def steps() -> dict[str, str]:
        with trail.timed("db", "find common_activities"):
            pass
        return {}

    app.add_middleware(BaseHTTPMiddleware, dispatch=trace_requests)
    app.add_middleware(BaseHTTPMiddleware, dispatch=measure_requests)
    app.add_middleware(CorrelationIdMiddleware)
    return app


def test_the_middleware_records_the_route_template_not_the_real_path():
    tracer = _Tracer()
    client = TestClient(_app(tracer))

    client.get("/items/secret-id-123?q=검색어")

    (call,) = tracer.calls
    assert call["route"] == "/items/{item_id}"
    assert "secret-id-123" not in str(call)
    assert "검색어" not in str(call)
    assert call["status"] == 200
    assert call["tags"]["machine"] == "taco-crawling-vm"
    assert call["finished_at"] >= call["started_at"]


def test_the_caller_kind_is_recorded_so_people_can_be_told_from_programs():
    tracer = _Tracer()
    client = TestClient(_app(tracer))

    client.get("/items/1", headers={"user-agent": "Mozilla/5.0 (Windows NT 10.0)"})
    client.get("/items/1", headers={"user-agent": "node"})

    assert [call["tags"]["client_kind"] for call in tracer.calls] == ["browser", "program"]


def test_a_person_behind_the_web_server_is_told_apart_from_a_program():
    tracer = _Tracer()
    client = TestClient(_app(tracer, analytics=MagicMock()))
    seen = {"user-agent": "node", "x-posthog-distinct-id": str(uuid.uuid4())}

    client.get("/items/1", headers=seen)
    client.get("/items/1", headers={"user-agent": "node"})

    assert [call["tags"]["client_kind"] for call in tracer.calls] == ["program", "program"]
    assert [call["tags"]["known_by"] for call in tracer.calls] == ["browser_tool", "none"]


def test_quiet_paths_are_not_recorded():
    tracer = _Tracer()
    TestClient(_app(tracer)).get("/health")
    assert tracer.calls == []


def test_a_crashed_request_is_still_recorded_as_a_server_error():
    tracer = _Tracer()
    client = TestClient(_app(tracer), raise_server_exceptions=False)

    client.get("/boom")

    (call,) = tracer.calls
    assert call["status"] == 500


def test_without_a_tracer_the_request_just_passes():
    response = TestClient(_app(None)).get("/items/1")
    assert response.status_code == 200


def test_what_the_request_did_becomes_its_spans():
    wire = Envelopes()
    tracker = _tracker(wire, traces_sample_rate=1.0)
    steps = [
        Step("db", "find common_activities", 1_700_000_000.05, 120.0),
        Step("log", "읽었다", 1_700_000_000.2),
        Step("http", "POST embedding", 1_700_000_000.2, 40.0, "error"),
    ]
    _record(tracker, trail=steps)
    (event,) = wire.events
    root = event["contexts"]["trace"]
    assert [(one["op"], one["description"], one["status"]) for one in event["spans"]] == [
        ("db", "find common_activities", "ok"),
        ("http.client", "POST embedding", "internal_error"),
    ]
    assert {one["parent_span_id"] for one in event["spans"]} == {root["span_id"]}
    assert {one["trace_id"] for one in event["spans"]} == {root["trace_id"]}
    assert round(event["spans"][0]["timestamp"] - event["spans"][0]["start_timestamp"], 3) == 0.12


def test_steps_taken_in_a_worker_thread_reach_the_tracer():
    """동기 경로는 다른 스레드에서 돈다. 거기서 남긴 걸음이 사라지면 구간이 늘 비어 있다."""
    tracer = _Tracer()
    TestClient(_app(tracer)).get("/steps")
    assert [one.message for one in tracer.calls[0]["trail"]] == ["find common_activities"]


def test_paths_no_route_serves_are_not_recorded():
    tracer = _Tracer()
    TestClient(_app(tracer)).get("/wp-login.php")
    assert tracer.calls == []
