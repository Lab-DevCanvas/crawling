"""**커넥션이 죽은 것**을 서버 결함과 가르는지.

## 왜 이 확인이 필요한가

2026-12-10 오후, 알림이 `OperationalError ← ProtocolViolation / 메시지: database removed`로
왔다. DB는 살아 있었다. 그 말은 우리 DB가 한 것이 아니라 사이에 있는 연결 풀러가 한 것이고
(pgbouncer는 설정을 다시 읽거나 자동 생성 DB가 만료될 때 `FATAL`/`08P01`로 클라이언트를
끊는다), 손쓸 일이 없는 고장이었다.

그런데 그것이 500과 FAILURE로 왔다. **손쓸 일이 없는 고장을 손쓰라고 부르면, 정작 손쓸 일이
왔을 때 사람이 믿지 않는다.** 그래서 두 가지를 고정한다 — 알아보는가(아래 앞쪽), 그리고
알아본 뒤에 다르게 다루는가(뒤쪽).
"""

from __future__ import annotations

import contextlib
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.errors.handlers import unhandled_exception_handler
from src.core.ports.alerting import AlertLevel
from src.shared.errors.storage import (
    CONNECTION_LOST_SQLSTATES,
    IN_DOUBT_SQLSTATE,
    RETRY_AFTER_SECONDS,
    connection_was_lost,
    sqlstate_of,
)
from tests.unit.test_server_error_alerts import _Recorder


class _LevelRecorder(_Recorder):
    """등급까지 기억하는 대역. 공용 대역은 제목·예외·맥락만 기억하는데, 이 변경이 고정하려는
    것은 **등급**이다 — 재지 않으면 다시 FAILURE로 돌아가도 아무도 모른다.
    """

    def __init__(self) -> None:
        super().__init__()
        self.levels: list[AlertLevel] = []

    def send_exception(self, title, exc, level, *, context=(), trace_id=""):
        self.levels.append(level)
        return super().send_exception(title, exc, level, context=context, trace_id=trace_id)


class _Diagnostic:
    """psycopg가 예외에 달아 주는 `diag` — 서버가 보낸 필드들."""

    severity = "FATAL"
    severity_nonlocalized = "FATAL"


class _DriverError(Exception):
    """드라이버가 올리는 예외의 모양만 흉내 낸다.

    진짜 psycopg를 쓰지 않는 이유: 이 판단은 **예외가 들고 있는 이름만** 보도록 지었다.
    드라이버를 바꿔도 그 계약이 유지되는지를 재려면 대역이 맞다.
    """

    def __init__(self, message: str, sqlstate: str) -> None:
        super().__init__(message)
        self.sqlstate = sqlstate
        self.diag = _Diagnostic()


def _wrapped(sqlstate: str) -> Exception:
    """ORM이 드라이버 예외를 감싼 모양 — 오늘 실제로 온 것과 같은 사슬."""
    try:
        raise _DriverError("database removed", sqlstate)
    except _DriverError as cause:
        outer = RuntimeError("(psycopg.errors.ProtocolViolation) database removed")
        outer.__cause__ = cause
        return outer


@pytest.mark.parametrize("state", sorted(CONNECTION_LOST_SQLSTATES))
def test_every_connection_state_is_recognised_through_the_wrapper(state):
    """SQLSTATE는 **안쪽** 예외만 들고 있다. 겉만 보면 전부 놓친다 — 겉은 ORM의 감싸기다."""
    assert connection_was_lost(_wrapped(state)), state


def test_the_pooler_message_from_today_is_recognised():
    """오늘 온 그것. `08P01`이 이 집합에 없으면 이 기능 전체가 그 사건을 놓친다."""
    assert "08P01" in CONNECTION_LOST_SQLSTATES
    assert connection_was_lost(_wrapped("08P01"))


def test_an_in_doubt_commit_is_also_recognised_but_kept_apart():
    """커밋을 보낸 뒤 끊긴 것(`08007`)도 커넥션이 죽은 것이다 — 그러나 **다시 해도 되는**
    나머지와 같은 칸에 두지 않는다. 재시도를 넣는 사람이 이 둘을 섞으면 중복이 생긴다."""
    assert connection_was_lost(_wrapped(IN_DOUBT_SQLSTATE))
    assert IN_DOUBT_SQLSTATE not in CONNECTION_LOST_SQLSTATES


def test_the_pool_marking_a_connection_dead_is_enough():
    """SQLSTATE가 없어도 풀이 커넥션을 죽은 것으로 표시했으면 그것이 답이다."""
    error = RuntimeError("server closed the connection unexpectedly")
    error.connection_invalidated = True  # type: ignore[attr-defined]

    assert connection_was_lost(error)


def test_an_ordinary_bug_is_not_mistaken_for_a_lost_connection():
    """여기가 넓어지면 **우리 코드의 버그가 503으로 조용히 나간다** — 가장 비싼 오판이다."""
    assert not connection_was_lost(RuntimeError("의존이 죽었다"))
    assert not connection_was_lost(ValueError("database removed"))
    assert not connection_was_lost(_wrapped("23505"))  # unique_violation — 우리 잘못이다
    assert not sqlstate_of(RuntimeError("아무것도 없다"))


def _app_that_loses_its_connection(recorder: _Recorder) -> FastAPI:
    app = FastAPI()
    app.add_exception_handler(Exception, unhandled_exception_handler)

    @app.get("/boom")
    def boom() -> None:
        raise _wrapped("08P01")

    app.state.alerts = recorder
    return app


def test_a_lost_connection_answers_503_and_says_when_to_come_back():
    """500이 아니다. 500은 "다시 해도 소용없다"로 읽히고, 이것은 그 반대다."""
    recorder = _Recorder()

    with TestClient(
        _app_that_loses_its_connection(recorder), raise_server_exceptions=False
    ) as client:
        answer = client.get("/boom")

    assert answer.status_code == 503
    assert answer.headers["Retry-After"] == str(RETRY_AFTER_SECONDS)
    assert answer.json()["code"] == "STORAGE_UNAVAILABLE"
    assert "internal server error" not in answer.text


def test_a_lost_connection_does_not_ring_at_once():
    """등급이 낮아도 **올 때마다 오면** 채널은 똑같이 시끄럽다. 풀러가 설정을 다시 읽는
    순간에는 여러 요청이 동시에 끊겨, 한 사건이 알림 여러 개가 된다.

    운영자 결정(2026-12-10): 이런 것은 하루 요약으로 묶는다.
    """
    recorder = _LevelRecorder()

    with TestClient(
        _app_that_loses_its_connection(recorder), raise_server_exceptions=False
    ) as client:
        for _ in range(5):
            client.get("/boom")

    assert recorder.exceptions == [], "개별 사건을 그때그때 보냈다"
    assert recorder.sent == [], "요약도 아직 보낼 때가 아니다(같은 날이다)"


def test_the_day_is_reported_once_the_day_turns():
    """묶는 것과 **삼키는 것**은 다르다. 날이 바뀌면 센 것이 나가야 한다 — 나가지 않으면
    "조용히 삼킨다"가 되고, 풀러가 정말 아픈 날을 아무도 모른다.

    여기서 요약의 알맹이도 함께 고정한다: 날짜와 건수가 없으면 요약은 "뭔가 있었다"밖에
    말하지 못한다.
    """
    from datetime import UTC, datetime

    from src.shared.errors.digest import DailyDigest, digest_lines

    digest = DailyDigest()
    monday = datetime(2026, 12, 7, 23, 0, tzinfo=UTC)
    tuesday = datetime(2026, 12, 8, 1, 0, tzinfo=UTC)

    assert digest.add("ProtocolViolation", now=monday) is None, "첫 사건에 바로 보냈다"
    assert digest.add("OperationalError", now=monday) is None

    finished = digest.add("ProtocolViolation", now=tuesday)

    assert finished is not None, "날이 바뀌었는데 지난 날을 보내지 않았다"
    day, counted, kinds = finished
    assert day.isoformat() == "2026-12-07"
    assert counted == 2
    assert kinds == {"ProtocolViolation": 1, "OperationalError": 1}

    lines = digest_lines(day, counted, kinds)
    assert any("2026-12-07" in line for line in lines)
    assert any("2" in line for line in lines)


def test_a_quiet_day_says_nothing():
    """날짜만 바뀌었다고 "어제 0번"을 보내면, 그 알림이 매일 울리는 알림이 되어 사람이 채널
    전체를 읽지 않게 된다. 이 저장소의 다른 알림도 같은 규칙을 따른다.
    """

    from src.shared.errors.digest import DailyDigest

    digest = DailyDigest()

    assert digest.pending() is None
    assert digest.drain() is None


def test_what_is_counted_is_not_lost_without_being_told():
    """메모리에 모으므로 프로세스가 다시 뜨면 셈이 사라진다 — 그 대가는 받아들였다. 그래서
    **적어도 로그에는** 남아야 한다. 남지 않으면 요약을 놓친 날의 사건이 어디에도 없다.
    """
    recorder = _LevelRecorder()

    with (
        TestClient(
            _app_that_loses_its_connection(recorder), raise_server_exceptions=False
        ) as client,
        caplog_at_info() as records,
    ):
        client.get("/boom")

    assert any("storage connection lost" in one for one in records), (
        "요약을 놓치면 이 사건은 어디에도 남지 않는다"
    )


def test_a_real_bug_still_shouts():
    """반대쪽도 고정한다 — 평범한 버그는 여전히 500이고 FAILURE다. 위 완화가 넓어져 이것까지
    삼키면, 고쳐야 할 것이 조용해진다."""
    recorder = _LevelRecorder()
    app = FastAPI()
    app.add_exception_handler(Exception, unhandled_exception_handler)

    @app.get("/bug")
    def bug() -> None:
        raise ValueError("우리 코드가 틀렸다")

    app.state.alerts = recorder

    with TestClient(app, raise_server_exceptions=False) as client:
        answer = client.get("/bug")

    assert answer.status_code == 500
    assert "Retry-After" not in answer.headers
    assert recorder.levels == [AlertLevel.FAILURE]


@contextlib.contextmanager
def caplog_at_info():
    """`logging`에 들어온 글을 모은다 — `caplog` 픽스처 대신 쓰는 이유: 이 확인이 보려는 것은
    **특정 로거 하나**가 아니라 "어딘가에 남았는가"다."""
    collected: list[str] = []

    class _Catch(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            collected.append(record.getMessage())

    handler = _Catch()
    root = logging.getLogger()
    before = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    try:
        yield collected
    finally:
        root.removeHandler(handler)
        root.setLevel(before)
