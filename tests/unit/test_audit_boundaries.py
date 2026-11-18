"""배치 회차의 경계가 **원장에 남는지**, 그리고 요약이 실제로 나가는지.

## 왜 시작까지 남겨야 하는가

끝만 남기면 **끝나지 않은 회차가 기록에 아예 없다.** 프로세스가 메모리 상한에 걸려 죽거나 기계가
재부팅되면 끝을 적을 기회가 없고, 그러면 그 회차는 "없었던 것"으로 남는다 — 가장 조용한 실패다.
시작을 먼저 적어 두면 끝이 없는 회차가 눈에 보인다(하루 요약이 그 수를 센다).
"""

from __future__ import annotations

import pytest

from scripts import audit_trail, daily_digest
from scripts.orchestration.notifications import Delivery as _Delivery
from src.core.types.audit_event import AuditEvent, AuditKind, AuditOutcome
from src.shared.observability.trace_context import UNKNOWN_TRACE_ID, current_trace_id


class _Ledger:
    def __init__(self, *, broken: bool = False) -> None:
        self.events: list[AuditEvent] = []
        self._broken = broken

    def record(self, event: AuditEvent) -> None:
        if self._broken:
            raise RuntimeError("원장이 죽었다")
        self.events.append(event)


@pytest.fixture
def ledger(monkeypatch):
    def install(*, broken: bool = False) -> _Ledger:
        made = _Ledger(broken=broken)
        monkeypatch.setattr(audit_trail, "_repository", lambda: made)
        return made

    return install


def test_a_round_leaves_a_start_and_an_end(ledger):
    made = ledger()

    with audit_trail.audited_round("search_sync.once") as detail:
        detail["done"] = 7

    assert [event.outcome for event in made.events] == [AuditOutcome.STARTED, AuditOutcome.OK]
    assert made.events[-1].detail == {"done": 7}, "회차가 무엇을 했는지 적지 않았다"
    assert made.events[-1].duration_ms is not None
    assert all(event.kind is AuditKind.ROUND for event in made.events)


def test_a_failed_round_is_recorded_and_still_raises(ledger):
    """삼키면 **실패가 성공으로 보인다** — 기록은 일을 설명하는 수단이고 결과를 바꾸지 않는다."""
    made = ledger()

    with pytest.raises(ValueError), audit_trail.audited_round("index_ai_search.all"):
        raise ValueError("모양 불일치")

    assert made.events[-1].outcome is AuditOutcome.FAILED
    assert made.events[-1].detail["error"] == "ValueError"


def test_a_broken_ledger_does_not_break_the_round(ledger):
    """원장이 죽었다고 색인을 멈추면 **고칠 곳이 아닌 곳이 멈춘다.**"""
    ledger(broken=True)

    with audit_trail.audited_round("search_sync.once"):
        pass


def test_a_missing_ledger_does_not_break_the_round(monkeypatch):
    monkeypatch.setattr(audit_trail, "_repository", lambda: None)

    with audit_trail.audited_round("search_sync.once"):
        pass


def test_the_round_adopts_the_handle_it_was_given(monkeypatch, ledger):
    """깨운 쪽이 넣은 글자를 그대로 써야 **알림과 이어진다.**"""
    made = ledger()
    settings = audit_trail.get_settings().model_copy(update={"trace_id": "index_changes-abc"})
    monkeypatch.setattr(audit_trail, "get_settings", lambda: settings)

    with audit_trail.audited_round("search_sync.once"):
        assert current_trace_id() == "index_changes-abc"

    assert made.events[0].trace_id == "index_changes-abc"


def test_without_a_handle_it_does_not_invent_one(monkeypatch):
    """없는 값을 만들어 넣으면 깨운 쪽의 알림과 **다른 글자**가 된다 — 반쪽만 찾힌다."""
    settings = audit_trail.get_settings().model_copy(update={"trace_id": ""})
    monkeypatch.setattr(audit_trail, "get_settings", lambda: settings)

    assert audit_trail.adopt_inherited_trace() in (UNKNOWN_TRACE_ID, current_trace_id())


# ---------------------------------------------------------------------------
# 하루 요약이 실제로 나가는가
# ---------------------------------------------------------------------------
class _Repository:
    def __init__(self, tally: dict[str, int], events: tuple[AuditEvent, ...] = ()) -> None:
        self._tally = tally
        self._events = events

    def tally(self, moment) -> dict[str, int]:  # noqa: ANN001
        return self._tally

    def since(self, moment, *, limit: int = 200):  # noqa: ANN001
        return self._events


@pytest.fixture
def digest(monkeypatch):
    def install(tally: dict[str, int], events: tuple[AuditEvent, ...] = ()) -> list[tuple]:
        monkeypatch.setattr(daily_digest, "get_batch_db", lambda: object())
        monkeypatch.setattr(daily_digest, "AuditRepository", lambda db: _Repository(tally, events))
        sent: list[tuple] = []
        monkeypatch.setattr(
            daily_digest,
            "notify",
            lambda target, title, lines, severity=None: (
                sent.append((title, lines, severity)) or _Delivery.SENT
            ),
        )
        return sent

    return install


def test_the_digest_goes_out_green_on_a_clean_day(digest):
    sent = digest({"round:started": 2, "round:ok": 2})

    assert daily_digest.main([]) == 0
    (title, lines, severity) = sent[0]
    assert severity is daily_digest.Severity.SUCCESS
    assert any("성공 2" in line for line in lines)
    assert title


def test_a_day_with_failures_is_not_sent_as_success(digest):
    """성공 색으로 보내면 "요약이 왔다"는 안심이 **실패를 덮는다.**"""
    failed = AuditEvent(
        at=daily_digest._window(0),
        trace_id="index-abc",
        kind=AuditKind.ROUND,
        action="search_sync.once",
        outcome=AuditOutcome.FAILED,
    )
    sent = digest({"round:started": 1, "round:failed": 1}, (failed,))

    assert daily_digest.main([]) == 0
    assert sent[0][2] is daily_digest.Severity.WARNING
    assert any("index-abc" in line for line in sent[0][1])


def test_a_dry_run_sends_nothing(digest, capsys):
    """사람이 모양을 확인하는 길 — 그 길에서 채널로 글이 나가면 쓸 수 없는 길이 된다."""
    sent = digest({"round:ok": 1})

    assert daily_digest.main(["--dry-run"]) == 0
    assert not sent
    assert capsys.readouterr().out.strip()


def test_a_nonsense_window_is_refused():
    with pytest.raises(SystemExit):
        daily_digest.main(["--hours", "0"])
