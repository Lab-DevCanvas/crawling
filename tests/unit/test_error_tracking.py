"""오류 추적 — 한 번만 남고, 알림과 이어지고, 사용자의 글이 나가지 않는지.

SDK의 전송 자리에 대역을 꽂아 **실제로 나가는 봉투**를 본다. SDK가 스스로 덧붙이는 칸까지 봐야
"본문이 나가지 않는다"를 말할 수 있다.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sentry_sdk.transport import Transport

from scripts import audit_trail
from src.api.deps import get_ai_search_service
from src.api.errors.delivery import ReportQueue
from src.api.errors.handlers import app_error_handler, unhandled_exception_handler
from src.api.main import app as real_app
from src.api.middleware.correlation import CorrelationIdMiddleware
from src.core.ports.alerting import AlertDelivery
from src.infra import error_tracking_sentry as tracking
from src.infra.error_tracking_sentry import SentryErrors, build_error_tracker
from src.shared.config import Settings
from src.shared.errors.base import AppError, NotFoundError, ServiceUnavailableError
from src.shared.observability.trail import Step
from tests.unit.test_ai_search import Backend, service

DSN = "https://public@sentry.invalid/42"
SECRET = "서울 사는 스물셋인데 받을 지원금"


class Envelopes(Transport):
    """나갈 봉투를 모은다."""

    def __init__(self, *, fails: bool = False):
        super().__init__()
        self.sent: list[bytes] = []
        self._fails = fails

    def capture_envelope(self, envelope):
        if self._fails:
            raise ConnectionError("닿지 않는다")
        self.sent.append(envelope.serialize())

    @property
    def events(self) -> list[dict]:
        return [json.loads(one.split(b"\n")[2]) for one in self.sent]

    @property
    def text(self) -> str:
        return json.dumps(self.events, ensure_ascii=False) + b"".join(self.sent).decode("utf-8")


def _tracker(wire: Envelopes, **changes) -> SentryErrors:
    settings = {
        "org_slug": "taco",
        "sample_rate": 1.0,
        "environment": "prod",
        "machine": "taco-crawling-vm",
        "release": "abc123",
        **changes,
    }
    return SentryErrors(DSN, transport=wire, **settings)


class Alerts:
    """보낸 알림의 정황 줄을 모은다."""

    def __init__(self):
        self.contexts: list[tuple[str, ...]] = []
        self.traces: list[str] = []

    def send_exception(self, title, exc, level, *, context=(), trace_id=""):
        self.contexts.append(context)
        self.traces.append(trace_id)
        return AlertDelivery.SENT


class _Down(ServiceUnavailableError):
    code = "AI_DOWN"


def _api(errors, alerts=None) -> TestClient:
    app = FastAPI()
    app.add_middleware(CorrelationIdMiddleware)
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
    app.state.errors, app.state.alerts = errors, alerts

    @app.post("/things/{thing_id}")
    def boom(thing_id: str, body: dict) -> None:
        message = body["message"]
        raise RuntimeError(f"처리하지 못했다: {message}")

    @app.get("/known")
    def known() -> None:
        raise NotFoundError("정해 둔 응답")

    @app.get("/named")
    def named() -> None:
        raise _Down("모델이 답하지 않는다", details={"provider": "embedding", "token": "letmein"})

    @app.get("/lost")
    def lost() -> None:
        error = RuntimeError("끊겼다")
        error.connection_invalidated = True
        raise error

    return TestClient(app, raise_server_exceptions=False)


def _break(client: TestClient):
    return client.post(
        f"/things/{SECRET}",
        params={"q": SECRET},
        json={"message": SECRET},
        headers={"Authorization": "Bearer letmein", "Cookie": "session=letmein"},
    )


def test_one_failure_is_one_event_joined_to_its_alert():
    wire, alerts = Envelopes(), Alerts()
    response = _break(_api(_tracker(wire), alerts))

    assert response.status_code == 500
    assert len(wire.sent) == 1, "오류 하나가 한 번만 남아야 한다"
    event = wire.events[0]
    trace_id = response.json()["correlationId"]
    assert event["tags"] == {
        "method": "POST",
        "route": "/things/{thing_id}",
        "status": "500",
        "machine": "unknown",
        "trace_id": trace_id,
    }
    assert event["transaction"] == "POST /things/{thing_id}"
    assert alerts.traces == [trace_id]
    assert (
        "Sentry: https://sentry.io/organizations/taco/issues/?query=id%3A" + event["event_id"]
        in alerts.contexts[0]
    )


def test_the_event_names_the_deployed_commit():
    wire = Envelopes()
    _break(_api(_tracker(wire)))
    _break(_api(_tracker(wire, release="")))

    assert [one["release"] for one in wire.events] == ["abc123", "unknown"]


def test_the_request_itself_never_leaves_but_the_reason_does():
    wire = Envelopes()
    _break(_api(_tracker(wire)))

    for hidden in ("letmein", "q="):
        assert hidden not in wire.text
    event = wire.events[0]
    assert not {"request", "user", "extra", "modules"} & set(event)
    assert set(event["contexts"]) == {"trace"}
    assert set(event["contexts"]["trace"]) == {"trace_id", "span_id"}
    value = event["exception"]["values"][-1]
    assert value["type"] == "RuntimeError"
    assert value["value"].startswith("처리하지 못했다"), "이유를 읽을 수 없으면 목록이 쓸모없다"
    frames = value["stacktrace"]["frames"]
    assert frames[-1]["function"] == "boom", "어디서 터졌는지는 남아야 한다"
    assert all("vars" not in frame for frame in frames)


class _Form(BaseModel):
    age: int


def _validation_error() -> Exception:
    try:
        _Form(age="서울 사는 스물셋")
    except ValueError as error:
        return error
    raise AssertionError


@pytest.mark.parametrize(
    ("error", "kept", "gone"),
    [
        (_validation_error(), "int_parsing", "스물셋"),
        (RuntimeError("전화 010-1234-5678, 메일 a@b.co"), "전화", "1234-5678"),
        (
            RuntimeError("(x) boom\n[SQL: SELECT 1]\n[parameters: ('홍길동',)]"),
            "SELECT 1",
            "홍길동",
        ),
        (RuntimeError('E11000 dup key: { email: "홍길동" }'), "E11000", "홍길동"),
    ],
    ids=["pydantic", "personal numbers", "sql", "mongo"],
)
def test_the_reason_leaves_without_the_values_in_it(error, kept, gone):
    wire = Envelopes()
    _tracker(wire).capture(error, trace_id="t", tags={"action": "x"})
    value = wire.events[0]["exception"]["values"][-1]["value"]
    assert kept in value and gone not in value


def test_the_steps_before_the_failure_are_on_the_event():
    wire = Envelopes()
    steps = [
        Step("log", "질문을 읽었다 010-1234-5678", 1_700_000_000.0),
        Step("db", "find common_activities", 1_700_000_001.0, 12.34, "info", {"store": "mongodb"}),
    ]
    _tracker(wire).capture(RuntimeError("x"), trace_id="t", tags={}, trail=steps)
    crumbs = wire.events[0]["breadcrumbs"]["values"]
    assert [one["category"] for one in crumbs] == ["log", "db"]
    assert crumbs[1]["data"] == {"store": "mongodb", "duration_ms": 12.3}
    assert "1234-5678" not in wire.text


def test_a_failure_we_named_ourselves_is_tracked_and_alerted():
    """5xx로 답하기로 정한 오류도 우리 쪽의 고장이다. 이름이 있다고 조용하면 아무도 모른다."""
    wire, alerts = Envelopes(), Alerts()
    response = _api(_tracker(wire), alerts).get("/named")
    assert response.status_code == 503
    (event,) = wire.events
    assert event["tags"]["error_code"] == "AI_DOWN" and event["tags"]["status"] == "503"
    assert event["contexts"]["error"] == {
        "code": "AI_DOWN",
        "details": {"provider": "embedding", "token": "***REDACTED***"},
    }
    assert any(event["event_id"] in line for line in alerts.contexts[0])


def test_only_listed_fields_survive_whatever_the_sdk_adds():
    """SDK가 새 칸을 더하거나 누가 통합을 켜도 남길 칸만 나간다."""
    sent = tracking._outgoing(
        {
            "event_id": "1",
            "request": {
                "data": SECRET,
                "cookies": SECRET,
                "headers": SECRET,
                "query_string": SECRET,
            },
            "user": {"id": SECRET},
            "breadcrumbs": {"values": [{"message": SECRET}]},
            "a_new_field": SECRET,
            "exception": {"values": [{"type": "E", "stacktrace": {"frames": [{"vars": SECRET}]}}]},
        }
    )
    assert SECRET not in json.dumps(sent, ensure_ascii=False)


def test_expected_responses_are_not_tracked():
    wire = Envelopes()
    client = _api(_tracker(wire))
    client.get("/known")
    client.get("/lost")
    assert wire.sent == []


def test_without_an_org_the_alert_still_names_the_event():
    wire, alerts = Envelopes(), Alerts()
    _break(_api(_tracker(wire, org_slug=""), alerts))
    assert any(wire.events[0]["event_id"] in line for line in alerts.contexts[0])


@pytest.mark.parametrize(
    "tracker",
    [
        lambda: None,
        lambda: _tracker(Envelopes(fails=True)),
        lambda: _tracker(Envelopes(), sample_rate=0.0),
    ],
    ids=["no key", "transport raises", "sampled out"],
)
def test_the_alert_and_the_response_do_not_depend_on_tracking(tracker):
    alerts = Alerts()
    response = _break(_api(tracker(), alerts))
    assert response.status_code == 500
    assert response.json()["code"] == "INTERNAL_ERROR"
    assert len(alerts.contexts) == 1
    assert len(alerts.contexts[0]) == 2, "추적하지 않은 오류의 알림은 전과 같아야 한다"


def test_a_search_that_breaks_mid_stream_is_tracked_once(client):
    """응답이 이미 시작된 검색은 중앙 핸들러에 닿지 않는다 — 그 오류만 조용히 사라지지 않게 한다."""
    wire, backend, alerts = Envelopes(), Backend(), Alerts()

    async def broken(command, as_of):
        raise KeyError(SECRET)

    backend.interpret = broken
    real_app.dependency_overrides[get_ai_search_service] = lambda: service(backend)
    real_app.state.errors, real_app.state.alerts = _tracker(wire), alerts
    # 보고는 응답 뒤에 간다. 줄을 닫으면 남은 것을 보낸 뒤에 돌아온다.
    real_app.state.reports = ReportQueue()
    response = client.post(
        "/ai/search", json={"message": SECRET}, headers={"Accept": "text/event-stream"}
    )
    real_app.state.reports.close()
    assert "INTERNAL_ERROR" in response.text
    assert len(wire.sent) == 1
    assert wire.events[0]["tags"]["route"] == "/ai/search"
    assert len(alerts.contexts) == 1, "가장 많이 쓰이는 기능의 고장이 알림 없이 지나가면 안 된다"


# --- 켜고 끄기 ---


def _settings(**values) -> Settings:
    return Settings(_env_file=None, **values)


def test_without_a_key_the_sdk_is_never_loaded(monkeypatch):
    for name in [one for one in sys.modules if one.startswith("sentry_sdk")]:
        monkeypatch.delitem(sys.modules, name)
    assert build_error_tracker(_settings(sentry_dsn="")) is None
    assert not [one for one in sys.modules if one.startswith("sentry_sdk")]


def test_a_wrong_key_turns_it_off_instead_of_failing():
    assert build_error_tracker(_settings(sentry_dsn="nonsense")) is None


def test_a_key_turns_it_on():
    tracker = build_error_tracker(_settings(sentry_dsn=DSN))
    assert isinstance(tracker, SentryErrors)
    options = tracker._client.options
    assert options["send_default_pii"] is False
    assert tracker._client.integrations == {}, "자동 수집이 켜지면 한 오류가 두 번 남는다"
    tracker.close()


# --- 배치 ---


def test_a_crashed_round_is_tracked_with_secrets_removed(monkeypatch):
    wire = Envelopes()
    monkeypatch.setattr(audit_trail, "_repository", lambda: None)
    monkeypatch.setenv("TRACE_ID", "round-1")
    monkeypatch.setattr(
        tracking,
        "build_error_tracker",
        lambda settings: _tracker(wire),
    )
    # 값을 줄 안에 적지 않는다 — 소스의 앞뒤 줄은 사건에 실리므로 적으면 이 시험이 스스로 내보낸다.
    key = "abcdef" * 4
    with pytest.raises(ValueError), audit_trail.audited_round("collect.all"):
        raise ValueError(f"거절됐다: https://a.invalid/?serviceKey={key}")

    event = wire.events[0]
    assert event["tags"] == {"action": "collect.all", "trace_id": "round-1"}
    assert event["exception"]["values"][-1]["value"].startswith("거절됐다")
    assert key not in wire.text


def test_a_crashed_round_keeps_its_own_error_when_tracking_breaks(monkeypatch):
    def broken(settings):
        raise RuntimeError("추적이 죽었다")

    monkeypatch.setattr(audit_trail, "_repository", lambda: None)
    monkeypatch.setattr(tracking, "build_error_tracker", broken)
    with pytest.raises(ValueError, match="원래 오류"), audit_trail.audited_round("collect.all"):
        raise ValueError("원래 오류")


def test_details_of_any_type_reach_the_event():
    """전송 형식이 모르는 값 하나가 사건 전체를 버리면, 알림은 없는 사건의 주소를 가리킨다."""
    wire = Envelopes()
    tracker = _tracker(wire)
    odd = {"at": datetime.now(UTC), "id": uuid4(), "set": {1}, "raw": b"x", "nan": float("nan")}
    assert tracker.capture(ValueError("x"), trace_id="t", tags={}, details={"error": odd})
    assert set(wire.events[0]["contexts"]["error"]) == set(odd)
