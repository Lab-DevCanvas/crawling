"""서버 오류가 **사람에게 가는지**, 그리고 도배하지 않는지.

왜 이 확인이 필요한가: 500을 로그에만 남기면 사람이 로그를 볼 이유가 생길 때까지 아무도
모르고, 그 이유는 보통 사용자의 제보다. 반대로 그대로 다 보내면 의존 하나가 죽은 순간 같은
예외가 초당 수십 번 나가고, 받는 쪽이 거절하기 시작해 **그때 들어온 다른 알림까지 버려진다.**
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.errors.handlers import unhandled_exception_handler
from src.core.ports.alerting import AlertDelivery, AlertLevel
from src.core.services.alert_throttle import AlertThrottle

KST = ZoneInfo("Asia/Seoul")


class _Recorder:
    """보낸 알림을 기억하는 대역 — 바깥에 말을 걸지 않는다."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, list[str], AlertLevel]] = []

    def send(self, title: str, lines: list[str], level: AlertLevel) -> AlertDelivery:
        self.sent.append((title, lines, level))
        return AlertDelivery.SENT


@pytest.fixture
def app_with_alerts():
    app = FastAPI()
    app.add_exception_handler(Exception, unhandled_exception_handler)

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("의존이 죽었다")

    @app.get("/other-boom")
    def other_boom() -> None:
        raise RuntimeError("다른 경로")

    recorder = _Recorder()
    app.state.alerts = recorder
    app.state.alert_throttle = AlertThrottle(window=timedelta(minutes=5))
    return app, recorder


def test_a_server_error_is_reported(app_with_alerts):
    app, recorder = app_with_alerts

    with TestClient(app, raise_server_exceptions=False) as client:
        client.get("/boom")

    assert len(recorder.sent) == 1
    title, lines, level = recorder.sent[0]
    assert level is AlertLevel.FAILURE
    body = "\n".join(lines)
    assert "RuntimeError" in body, "무엇이 터졌는지 적지 않았다"
    assert "/boom" in body, "어디서 터졌는지 적지 않았다"


def test_the_message_carries_the_stack_but_not_the_response(app_with_alerts):
    """스택 몇 줄은 넣는다 — 디스코드만 보고 원인을 좁힐 수 있어야 한다.

    사용자가 쓴 글은 넣지 않는다(개인정보). 그 결정은 본문을 "종류·경로·식별자·스택"으로
    좁힌 것으로 지켜진다 — 요청 본문을 읽는 코드가 여기 없다.
    """
    app, recorder = app_with_alerts

    with TestClient(app, raise_server_exceptions=False) as client:
        client.get("/boom")

    body = "\n".join(recorder.sent[0][1])

    assert "Traceback" in body or "line" in body, "스택이 비었다"
    assert "의존이 죽었다" in body, "예외 메시지가 스택에 없다"


def test_the_same_error_is_not_sent_twice_in_the_window(app_with_alerts):
    """도배를 막는다 — 받는 쪽이 거절하기 시작하면 중요한 알림이 함께 버려진다."""
    app, recorder = app_with_alerts

    with TestClient(app, raise_server_exceptions=False) as client:
        for _ in range(5):
            client.get("/boom")

    assert len(recorder.sent) == 1


def test_a_different_path_is_not_hidden_by_the_flood(app_with_alerts):
    """한 종류가 쏟아져도 **처음 보는 한 건은 간다** — 전체 건수만 제한하면 가려진다."""
    app, recorder = app_with_alerts

    with TestClient(app, raise_server_exceptions=False) as client:
        for _ in range(5):
            client.get("/boom")
        client.get("/other-boom")

    assert len(recorder.sent) == 2


def test_the_count_of_suppressed_errors_is_reported(app_with_alerts):
    """ "다섯 번"과 "오백 번"은 다른 상황이다 — 창 안에서 조용히 버리면 그 차이가 사라진다."""
    app, recorder = app_with_alerts
    throttle = AlertThrottle(window=timedelta(minutes=5))
    app.state.alert_throttle = throttle

    with TestClient(app, raise_server_exceptions=False) as client:
        for _ in range(4):
            client.get("/boom")
        # 창을 넘긴다.
        throttle._state = {
            kind: (stamp - timedelta(minutes=6), count)
            for kind, (stamp, count) in throttle._state.items()
        }
        client.get("/boom")

    assert "4건" in "\n".join(recorder.sent[1][1])


def test_without_a_sender_the_request_still_answers():
    """알림 수단이 없는 환경(시험·로컬)에서 응답이 막히지 않는다."""
    app = FastAPI()
    app.add_exception_handler(Exception, unhandled_exception_handler)

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("x")

    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get("/boom").status_code == 500


# ---------------------------------------------------------------------------
# 묶는 규칙 자체
# ---------------------------------------------------------------------------
def test_the_window_lets_the_kind_through_again_afterwards():
    throttle = AlertThrottle(window=timedelta(minutes=5))
    start = datetime(2026, 11, 16, 9, 0, tzinfo=KST)

    assert throttle.decide("a", start).should_send is True
    assert throttle.decide("a", start + timedelta(minutes=4)).should_send is False
    assert throttle.decide("a", start + timedelta(minutes=5)).should_send is True


def test_the_table_does_not_grow_without_bound():
    """종류가 입력에 따라 늘 수 있으면 이 표가 계속 자란다 — 알림이 메모리를 먹어선 안 된다."""
    throttle = AlertThrottle(window=timedelta(minutes=5), capacity=8)
    start = datetime(2026, 11, 16, 9, 0, tzinfo=KST)

    for index in range(50):
        throttle.decide(f"kind-{index}", start + timedelta(seconds=index))

    assert len(throttle._state) <= 8
