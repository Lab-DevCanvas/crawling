"""서버 오류가 **사람에게 가는지**, 그리고 그 글만으로 손을 쓸 수 있는지.

왜 이 확인이 필요한가: 500을 로그에만 남기면 사람이 로그를 볼 이유가 생길 때까지 아무도
모르고, 그 이유는 보통 사용자의 제보다. 그런데 **알림이 가는 것만으로는 부족하다** — 한동안
이 저장소의 알림은 역추적의 마지막 몇 줄만 실어 보냈고, 그 글로는 어디서 시작해 어떻게 거기
닿았는지 알 수 없어 결국 기계에 접속해야 했다.

묶지 않는다는 결정은 사람이 내렸다(사건을 하나도 놓지 않는 쪽). 그래서 "창 안에서 한 번만
간다"를 고정하던 확인은 **뒤집혀 있다** — 지금은 그 반대를 고정한다.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.errors.handlers import unhandled_exception_handler
from src.core.ports.alerting import AlertAttachment, AlertDelivery, AlertLevel
from src.infra.alerting import WebhookAlerts
from src.shared.config import get_settings


class _Recorder:
    """보낸 알림을 기억하는 대역 — 바깥에 말을 걸지 않는다."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, list[str], AlertLevel]] = []
        self.exceptions: list[tuple[str, BaseException, tuple[str, ...], str]] = []

    def send(
        self,
        title: str,
        lines: list[str],
        level: AlertLevel,
        *,
        attachments: tuple[AlertAttachment, ...] = (),
        trace_id: str = "",
    ) -> AlertDelivery:
        self.sent.append((title, lines, level))
        return AlertDelivery.SENT

    def send_exception(
        self,
        title: str,
        exc: BaseException,
        level: AlertLevel,
        *,
        context: tuple[str, ...] = (),
        trace_id: str = "",
    ) -> AlertDelivery:
        self.exceptions.append((title, exc, context, trace_id))
        return AlertDelivery.SENT


def _app(recorder: _Recorder | None = None) -> FastAPI:
    app = FastAPI()
    app.add_exception_handler(Exception, unhandled_exception_handler)

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("의존이 죽었다")

    if recorder is not None:
        app.state.alerts = recorder
    return app


@pytest.fixture
def app_with_alerts():
    recorder = _Recorder()
    return _app(recorder), recorder


def test_a_server_error_is_reported_with_the_exception_itself(app_with_alerts):
    """예외 **객체**를 넘긴다 — 글자로 바꿔 넘기면 역추적을 만들 재료가 그 자리에서 사라진다."""
    app, recorder = app_with_alerts

    with TestClient(app, raise_server_exceptions=False) as client:
        client.get("/boom")

    assert len(recorder.exceptions) == 1
    title, exc, context, trace_id = recorder.exceptions[0]
    assert isinstance(exc, RuntimeError), "예외가 아니라 다른 것을 넘겼다"
    assert str(exc) == "의존이 죽었다"
    assert any("/boom" in line for line in context), "어디서 터졌는지 적지 않았다"
    assert trace_id, "찾아갈 손잡이(요청 식별자)를 넘기지 않았다"
    assert title


def test_every_occurrence_is_sent(app_with_alerts):
    """묶지 않는다 — 창 안에서 버리면 **처음 것과 다른 고장이 사라진다.**

    사람이 그 대가를 알고 택했다: 받는 쪽이 거절하면 보내는 쪽이 기다렸다가 다시 보낸다
    (`scripts/orchestration/notifications.py`). 사건이 사라지지 않는 쪽이다.
    """
    app, recorder = app_with_alerts

    with TestClient(app, raise_server_exceptions=False) as client:
        for _ in range(5):
            client.get("/boom")

    assert len(recorder.exceptions) == 5


def test_without_a_sender_the_request_still_answers():
    """알림 수단이 없는 환경(시험·로컬)에서 응답이 막히지 않는다."""
    with TestClient(_app(), raise_server_exceptions=False) as client:
        assert client.get("/boom").status_code == 500


# ---------------------------------------------------------------------------
# 보내는 쪽이 실제로 **무엇을 담는가**
#
# 위 확인들은 "핸들러가 예외를 넘긴다"까지만 본다. 담기는 글이 쓸모 있는지는 보내는 쪽에서
# 봐야 하고, 그 자리를 비워 두면 역추적이 비어도 모든 확인이 초록이다.
# ---------------------------------------------------------------------------
def test_the_sent_message_carries_the_whole_call_path(monkeypatch):
    sent: dict[str, object] = {}

    def fake_notify(target, title, lines, severity=None, **kwargs):
        sent["lines"] = lines
        sent["kwargs"] = kwargs
        from scripts.orchestration.notifications import Delivery

        return Delivery.SENT

    monkeypatch.setattr("src.infra.alerting.notify", fake_notify)
    # 가리기는 **이미 있는 한 벌**이 한다(`src/shared/secret_scrub.py`). 그것이 설정에서 값을
    # 읽으므로, 여기서는 그 설정에 실제로 있는 이름의 값을 비밀로 세운다 — 가짜 가리개를
    # 넘기면 "가려졌다"가 이 시험의 대역 때문인지 그 한 벌 때문인지 가릴 수 없다.
    settings = get_settings().model_copy(update={"jwt_secret": "supersecretvalue"})
    monkeypatch.setattr("src.shared.secret_scrub.get_settings", lambda: settings)
    alerts = WebhookAlerts("https://example.invalid/hook")

    def deepest() -> None:
        raise KeyError("supersecretvalue")

    def middle() -> None:
        deepest()

    try:
        middle()
    except KeyError as error:
        alerts.send_exception("서버 오류", error, AlertLevel.FAILURE, trace_id="req-1")

    body = "\n".join(str(line) for line in sent["lines"])
    assert "부른 경로" in body, "어디서 시작해 어떻게 닿았는지가 없다"
    assert "middle" in body and "deepest" in body, "경로가 한 칸만 담겼다"
    assert "supersecretvalue" not in body, "비밀값이 요약에 그대로 나갔다"

    attachments = sent["kwargs"]["attachments"]
    assert len(attachments) == 1, "전문을 파일로 붙이지 않았다"
    assert "Traceback" in attachments[0].text, "첨부에 역추적이 없다"
    assert "supersecretvalue" not in attachments[0].text, "비밀값이 첨부로 나갔다"
    assert sent["kwargs"]["trace_id"] == "req-1"
    assert sent["kwargs"]["signature"], "같은 고장을 묶을 글자가 없다"
