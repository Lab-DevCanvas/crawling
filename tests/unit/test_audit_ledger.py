"""감사 원장 — **경계와 실패가 한 곳에 같은 모양으로** 모이는지.

## 왜 원장이 따로 필요한가

기계 안의 로그는 그 기계가 사는 동안, 그 기계의 보관 정책만큼만 남고 **기계마다 따로 쌓인다**.
수집은 한 기계, 색인은 다른 기계, 검색 요청은 또 다른 기계다 — 한 사건을 좇으려면 세 곳을
열어야 한다. 원장은 그 셋을 한 곳에 모아 추적 식별자 하나로 꺼낼 수 있게 한다.

그리고 **기록이 일을 깨뜨리지 않아야 한다**. 원장이 느리거나 죽었다고 사용자 요청이 500이
되면, 고칠 곳이 아닌 곳에 빨간불이 켜지고 멀쩡한 기능을 쓸 수 없게 된다.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

from scripts.daily_digest import build_lines
from src.api.services.request_audit import QUIET_PATHS, audit_requests
from src.core.types.audit_event import AuditEvent, AuditKind, AuditOutcome
from src.infra.repositories.audit_repository import RETENTION_DAYS, AuditRepository

KST = ZoneInfo("Asia/Seoul")
#: 시각을 **지금에서 거슬러** 잡는다. 날짜를 적어 두면 그 날이 보관 기간(TTL)보다 오래
#: 지나는 날 저장소가 문서를 지우고, 이 파일의 시험이 **코드가 바뀌지 않았는데도** 그날
#: 깨진다 — `search_queries` 쪽에서 실제로 그렇게 깨졌다. 기간은 저장소가 소유한다
#: (`RETENTION_DAYS`).
NOW = (datetime.now(UTC) - timedelta(days=1)).astimezone(KST)


def _event(**changes) -> AuditEvent:
    base = {
        "at": NOW,
        "trace_id": "index_changes-abc",
        "kind": AuditKind.ROUND,
        "action": "search_sync.once",
        "outcome": AuditOutcome.OK,
        "machine": "taco-rag-pilot-vm",
        "duration_ms": 1200,
        "detail": {"done": 3},
    }
    return AuditEvent(**{**base, **changes})


# ---------------------------------------------------------------------------
# 원장
# ---------------------------------------------------------------------------
def test_an_event_comes_back_as_it_went_in(fake_db):
    repository = AuditRepository(fake_db)

    repository.record(_event())
    (stored,) = repository.since(NOW - timedelta(hours=1))

    assert stored.trace_id == "index_changes-abc"
    assert stored.kind is AuditKind.ROUND
    assert stored.outcome is AuditOutcome.OK
    assert stored.detail == {"done": 3}
    assert stored.machine == "taco-rag-pilot-vm"


def test_the_store_expires_old_records_by_itself(fake_db):
    """지우는 작업을 따로 두면 **그 작업이 멈춘 것을 아무도 모른다** — 디스크만 조용히 줄어든다."""
    AuditRepository(fake_db).record(_event())

    indexes = fake_db["audit_events"].index_information()
    expiring = [one for one in indexes.values() if "expireAfterSeconds" in one]

    assert expiring, "기간 만료를 걸지 않았다"
    assert expiring[0]["expireAfterSeconds"] == RETENTION_DAYS * 24 * 60 * 60


def test_unreadable_outcomes_are_not_read_as_success(fake_db):
    """읽을 수 없는 결과를 성공으로 읽으면 **실패가 조용히 사라진다.**"""
    fake_db["audit_events"].insert_one({"at": NOW, "outcome": "뭔가-새-값", "kind": "round"})

    (stored,) = AuditRepository(fake_db).since(NOW - timedelta(hours=1))

    assert stored.outcome is AuditOutcome.FAILED


def test_the_tally_counts_by_kind_and_outcome(fake_db):
    repository = AuditRepository(fake_db)
    repository.record(_event())
    repository.record(_event(outcome=AuditOutcome.FAILED))
    repository.record(_event(kind=AuditKind.REQUEST, action="GET /x"))

    tally = repository.tally(NOW - timedelta(hours=1))

    assert tally["round:ok"] == 1
    assert tally["round:failed"] == 1
    assert tally["request:ok"] == 1


def test_a_record_outside_the_window_is_not_counted(fake_db):
    repository = AuditRepository(fake_db)
    repository.record(_event(at=NOW - timedelta(days=3)))

    assert repository.tally(NOW - timedelta(hours=1)) == {}


# ---------------------------------------------------------------------------
# 요청 경계
# ---------------------------------------------------------------------------
class _Ledger:
    def __init__(self, *, broken: bool = False) -> None:
        self.events: list[AuditEvent] = []
        self._broken = broken

    def record(self, event: AuditEvent) -> None:
        if self._broken:
            raise RuntimeError("원장이 죽었다")
        self.events.append(event)


def _app(ledger: _Ledger | None) -> FastAPI:
    app = FastAPI()
    app.add_middleware(BaseHTTPMiddleware, dispatch=audit_requests)

    @app.get("/thing")
    def thing() -> dict[str, str]:
        return {"ok": "yes"}

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"ok": "yes"}

    if ledger is not None:
        app.state.audit = ledger
        app.state.machine_role = "taco-crawling-vm"
    return app


def test_a_request_boundary_is_recorded():
    ledger = _Ledger()

    with TestClient(_app(ledger)) as client:
        client.get("/thing")

    (event,) = ledger.events
    assert event.kind is AuditKind.REQUEST
    assert event.action == "GET /thing"
    assert event.outcome is AuditOutcome.OK
    assert event.duration_ms is not None
    assert event.trace_id, "찾아갈 손잡이가 없다"
    assert event.machine == "taco-crawling-vm", "어느 기계의 것인지 적지 않았다"


@pytest.mark.parametrize("path", QUIET_PATHS)
def test_the_minute_by_minute_knocking_is_not_recorded(path):
    """외부 감시가 분 단위로 두드린다 — 그것까지 남기면 **사람이 찾는 사건이 묻힌다.**

    목록을 **전부** 돌린다. 앞의 하나만 보면 나머지 항목이 아무것도 가리지 못하는 상태가
    통과한다.
    """
    ledger = _Ledger()

    with TestClient(_app(ledger)) as client:
        client.get(path)

    assert not ledger.events


def test_a_quiet_path_is_the_whole_path_not_a_prefix():
    """비교가 정확히 일치다 — 머리만 적은 값은 **아무것도 가리지 않는다.**

    실제로 지표 경로는 `/metrics/summary`인데 목록에는 `/metrics`가 적혀 있었다. 그 항목은
    조용히 아무 경로도 가리지 않았고, 분 단위로 두드리는 그 경로가 원장에 그대로 쌓였다.
    """
    spec = json.loads(
        (Path(__file__).resolve().parents[2] / "openapi.json").read_text(encoding="utf-8")
    )
    wrong = [
        f"{quiet} → {real}"
        for real in spec["paths"]
        for quiet in QUIET_PATHS
        if real != quiet and real.startswith(quiet.rstrip("/") + "/")
    ]

    assert not wrong, "가리려는 경로의 머리만 적혀 있다 — " + "; ".join(wrong)


def test_a_server_error_is_recorded_as_a_failure():
    ledger = _Ledger()
    app = _app(ledger)

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("x")

    with TestClient(app, raise_server_exceptions=False) as client:
        client.get("/boom")

    assert ledger.events[-1].outcome is AuditOutcome.FAILED


def test_a_client_mistake_is_not_recorded_as_a_failure():
    """400대를 실패로 적으면 **잘못된 요청 하나가 하루 요약을 빨갛게 만든다.**"""
    ledger = _Ledger()

    with TestClient(_app(ledger)) as client:
        client.get("/nope")

    assert ledger.events[-1].outcome is AuditOutcome.OK


def test_a_broken_ledger_does_not_break_the_request():
    """기록은 일을 설명하는 수단이고 일 자체가 아니다."""
    with TestClient(_app(_Ledger(broken=True))) as client:
        assert client.get("/thing").status_code == 200


def test_without_a_ledger_the_request_still_answers():
    with TestClient(_app(None)) as client:
        assert client.get("/thing").status_code == 200


# ---------------------------------------------------------------------------
# 하루 요약
# ---------------------------------------------------------------------------
def test_an_empty_ledger_is_not_reported_as_a_quiet_day():
    """ "조용했다"와 "기록이 비었다"는 전혀 다른 상황이다 — 뒤쪽은 기록하는 길이 끊긴 것이다."""
    lines = build_lines({}, [], 25)

    assert any("하나도 없다" in line for line in lines)


def test_the_digest_counts_unfinished_rounds():
    """끝이 없는 회차는 **가장 조용한 실패**다 — 세지 않으면 없었던 것이 된다."""
    lines = build_lines({"round:started": 5, "round:ok": 3, "round:failed": 1}, [], 25)

    assert any("끝나지 않음 1" in line for line in lines)


def test_the_digest_names_the_failures_with_their_handles():
    lines = build_lines(
        {"round:started": 1, "round:failed": 1}, [("search_sync.once", "index-abc")], 25
    )
    body = "\n".join(lines)

    assert "search_sync.once" in body
    assert "index-abc" in body, "찾아갈 손잡이를 적지 않았다"


def test_a_flood_of_failures_does_not_fill_the_page():
    """실패가 쏟아진 날 요약이 목록으로만 채워지면, 그 장에서 읽어야 할 수치가 밀려난다."""
    failures = [(f"job-{index}", f"t-{index}") for index in range(40)]

    lines = build_lines({"round:failed": 40}, failures, 25)

    assert any("건 더" in line for line in lines)
    assert len(lines) < 25


# ---------------------------------------------------------------------------
# 밖에서 보는 점검 — 삼키는 설계의 대가를 덮는 자리
# ---------------------------------------------------------------------------
def test_a_ledger_that_was_never_written_is_only_a_warning(fake_db, capsys):
    """이 점검은 **배포되지 않은 코드보다 먼저 돌 수 있다.**

    상시 검증은 저장소의 최신 코드로 도는데 서버에는 아직 옛 버전이 서 있는 구간이 있다. 그때
    컬렉션은 아예 없고, 그 상태를 실패로 보면 배포 순서 때문에 **없는 고장을 알리게 된다** —
    실제로 그렇게 한 번 빨간불이 켜지고 이슈가 열렸다.
    """
    from scripts.verify_deployment import check_audit_trail

    check_audit_trail(fake_db)

    assert "아직 없다" in capsys.readouterr().out


def test_a_ledger_that_went_silent_is_a_failure(fake_db):
    """한 번이라도 쓰인 뒤에 조용해지는 것은 다른 사실이다 — 기록하는 길이 끊긴 것이다."""
    from scripts.verify_deployment import VerificationFailure, check_audit_trail

    AuditRepository(fake_db).record(_event(at=NOW - timedelta(days=5)))

    with pytest.raises(VerificationFailure, match="감사 기록"):
        check_audit_trail(fake_db)


def test_a_ledger_that_is_being_written_passes(fake_db, capsys):
    from datetime import UTC

    from scripts.verify_deployment import check_audit_trail

    AuditRepository(fake_db).record(_event(at=datetime.now(UTC)))

    check_audit_trail(fake_db)

    assert "쌓이고 있다" in capsys.readouterr().out
