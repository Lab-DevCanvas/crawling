"""실패의 **증거가 판정하는 자리까지 닿는지** — 그리고 한 사건이 하나로 엮이는지.

## 왜 이 확인이 필요한가

알림이 쓸모없었던 까닭은 보내는 코드가 아니라 **배선**에 있었다. 컨테이너가 남긴 출력은 작업
로그로 흘러갔고, 그 값이 작업 사이로 넘어가지 않아 판정하는 자리에 도착하지 않았다. 그래서
판정은 종료 코드만 들고 알림을 만들 수밖에 없었다 — 증거는 이미 손에 들어왔는데 버려졌다.

여기서 고정하는 것은 "그 값이 결과에 담겨 나오는가"다. 보내는 쪽만 보면, 담기지 않은 날에도
보내는 쪽 시험은 전부 초록이다.
"""

from __future__ import annotations

import logging

import pytest

from scripts.orchestration.containers import (
    CommandResult,
    ContainerSpec,
    SourceOutcome,
    collect_source,
    collection_failure_report,
    summarize,
)
from scripts.orchestration.indexing import (
    ComposeTarget,
    RemoteHost,
    build_index_argv,
    build_reindex_argv,
    drain_index,
    index_failure_report,
)
from scripts.orchestration.notifications import (
    Delivery,
    WebhookTarget,
    crash_alert,
    fail_with_alert,
)
from scripts.orchestration.trace import TRACE_ENV, sanitize, trace_for_run

TARGET = ComposeTarget(
    directory="/srv/app",
    compose_file="compose.yml",
    project_name="taco",
    env_files=(".env",),
    service="indexer",
    profile="batch",
)
HOST = RemoteHost(project="p", zone="z", name="vm")
SPEC = ContainerSpec(image="img", memory_limit="400m", env_file="/srv/.env")


# ---------------------------------------------------------------------------
# 색인 — 출력이 결과에 담겨 나오는가
# ---------------------------------------------------------------------------
def test_a_failed_index_round_carries_the_output_it_already_had():
    traceback_text = 'Traceback (most recent call last):\n  File "s.py"\nValueError: 모양'

    outcome = drain_index(
        HOST,
        TARGET,
        max_new_per_day=10,
        max_passes=1,
        runner=lambda _: CommandResult(exit_code=1, stdout="시작", stderr=traceback_text),
    )
    record = outcome.as_record()

    assert record["exit_code"] == 1
    assert "ValueError: 모양" in str(record["stderr"]), "실패 사유가 결과에서 사라졌다"
    assert "시작" in str(record["stdout"])
    assert record["command"], "무엇을 돌렸는지 적지 않았다"


def test_a_successful_round_does_not_drag_its_output_along():
    """성공한 회차의 출력은 수치가 이미 말해 준다 — 나르면 회차마다 저장소에 쌓인다."""
    summary = '{"received":0,"done":0,"failed":0,"embedded":0,"reused":0,"deferred":0,"abandoned":0,"failure_kinds":[]}'
    outcome = drain_index(
        HOST,
        TARGET,
        max_new_per_day=10,
        max_passes=1,
        runner=lambda _: CommandResult(exit_code=0, stdout=summary, stderr="경고 한 줄"),
    )

    assert outcome.as_record()["stderr"] == ""


def test_the_index_report_is_built_from_that_record():
    report = index_failure_report(
        {"exit_code": 1, "command": "docker compose run indexer", "stderr": "RuntimeError: x"},
        context=("추적: index_changes-abc",),
    )

    assert report is not None
    assert "RuntimeError: x" in "\n".join(report.summary)
    assert "추적: index_changes-abc" in report.full


def test_no_report_when_the_run_finished():
    """끝까지 돈 회차에는 보고를 만들지 않는다 — 건별 실패는 작업 이력 테이블이 갖는다."""
    assert index_failure_report({"exit_code": 0, "failed": 3}) is None


def test_a_round_that_gave_no_summary_says_what_it_printed():
    """요약을 못 읽은 회차는 작업을 죽인다 — 그 예외의 글에 **마지막 출력**이 함께 있어야 한다."""
    with pytest.raises(Exception, match="권한이 없다"):
        drain_index(
            HOST,
            TARGET,
            max_new_per_day=10,
            max_passes=1,
            runner=lambda _: CommandResult(exit_code=0, stdout="", stderr="권한이 없다"),
        )


# ---------------------------------------------------------------------------
# 수집 — 실패한 소스의 출력만 나른다
# ---------------------------------------------------------------------------
def test_a_failed_source_carries_its_output():
    outcome = collect_source(
        SPEC,
        "youthcenter",
        runner=lambda _: CommandResult(exit_code=1, stdout="", stderr="HTTPError 503"),
    )

    assert "HTTPError 503" in outcome.as_record()["output"]


def test_a_successful_source_does_not():
    outcome = collect_source(
        SPEC, "youthcenter", runner=lambda _: CommandResult(exit_code=0, stdout="끝", stderr="")
    )

    assert outcome.as_record()["output"] == ""


def test_the_collection_report_splits_the_sources():
    """소스마다 알림을 보내면 열세 소스가 함께 죽는 날 채널이 읽히지 않는다 — 한 장에 나눠 담는다."""
    summary = summarize(
        [
            SourceOutcome(source="a", exit_code=1, output="HTTPError 503"),
            SourceOutcome(source="b", exit_code=1, output="ValueError 모양"),
            SourceOutcome(source="c", exit_code=0, collected=5),
        ]
    )

    report = collection_failure_report(summary, context=("추적: collect-abc",))

    assert report is not None
    body = "\n".join(report.summary)
    assert "a" in body and "b" in body
    assert "=== a ===" in report.full and "=== b ===" in report.full
    assert "HTTPError 503" in report.full and "ValueError 모양" in report.full


def test_a_source_that_left_nothing_is_said_so():
    """결과 없이 끝난 소스는 출력이 없다 — **빈 자리를 비워 두면** 보고가 거짓말을 한다."""
    summary = summarize([SourceOutcome(source="a", exit_code=-1)])

    report = collection_failure_report(summary)

    assert report is not None
    assert "출력" in report.full


def test_no_report_when_every_source_succeeded():
    assert collection_failure_report(summarize([SourceOutcome(source="a", exit_code=0)])) is None


# ---------------------------------------------------------------------------
# 한 사건을 하나로 엮기
# ---------------------------------------------------------------------------
def test_the_same_round_always_gets_the_same_handle():
    """같은 회차의 두 작업이 다른 글자를 적으면 그 글자로 찾을 수 있는 것이 반쪽이 된다."""
    assert trace_for_run("index_changes", "run-1") == trace_for_run("index_changes", "run-1")
    assert trace_for_run("index_changes", "run-1") != trace_for_run("index_changes", "run-2")


@pytest.mark.parametrize("hostile", ["a; rm -rf /", "a$(whoami)", "a\nb", "a|b", "a`b`"])
def test_the_handle_cannot_carry_shell_meaning(hostile):
    """이 값은 원격 셸 명령에 박힌다 — 울타리에 걸리기 전에 모양을 좁힌다."""
    narrowed = sanitize(hostile)

    assert all(bad not in narrowed for bad in (";", "$", "|", "`", "\n"))


def test_the_handle_reaches_the_container(capsys):
    argv = build_index_argv(TARGET, max_new_per_day=10, trace_id="index_changes-abc")

    assert f"{TRACE_ENV}=index_changes-abc" in argv
    # 서비스 이름 **앞**에 와야 한다 — 뒤에 두면 compose가 그것을 컨테이너 안 명령으로 읽는다.
    assert argv.index(f"{TRACE_ENV}=index_changes-abc") < argv.index(TARGET.service)


def test_the_handle_reaches_the_full_reindex_too():
    argv = build_reindex_argv(
        TARGET, max_new_chunks=1, batch_limit=1, variant="baseline", trace_id="reindex-abc"
    )

    assert f"{TRACE_ENV}=reindex-abc" in argv
    assert argv.index(f"{TRACE_ENV}=reindex-abc") < argv.index(TARGET.service)


def test_without_a_handle_nothing_extra_is_added():
    """식별자가 없을 때 빈 덮어쓰기를 넣으면 **명령이 깨진다.**"""
    assert not any(TRACE_ENV in token for token in build_index_argv(TARGET, max_new_per_day=10))


# ---------------------------------------------------------------------------
# 죽은 작업 — 알림이 역추적을 싣는가
# ---------------------------------------------------------------------------
def test_a_dead_task_alert_carries_the_traceback(monkeypatch):
    """전에는 "자세한 사유는 그 작업의 로그에 있다"고 적어 보냈다 — 그 글로 할 수 있는 일이 없다."""
    sent: dict[str, object] = {}

    def fake_notify(target, title, lines, severity=None, **kwargs):
        sent["title"] = title
        sent["lines"] = lines
        sent["kwargs"] = kwargs
        return Delivery.SENT

    monkeypatch.setattr("scripts.orchestration.notifications.notify", fake_notify)

    def boom() -> None:
        raise ConnectionError("원격 접속이 끊겼다")

    try:
        boom()
    except ConnectionError as error:
        crash_alert(WebhookTarget(url="https://x.invalid"), logging.getLogger("t"))(
            {
                "task_instance": None,
                "task": "verify",
                "dag": "index_changes",
                "exception": error,
                "run_id": "run-1",
            }
        )

    body = "\n".join(str(line) for line in sent["lines"])
    assert "ConnectionError" in body, "무엇이 터졌는지 적지 않았다"
    assert "원격 접속이 끊겼다" in body, "예외가 말한 글이 없다"
    assert "부른 경로" in body, "어디서 시작해 어떻게 닿았는지가 없다"
    assert sent["kwargs"]["attachments"], "역추적 전문을 붙이지 않았다"
    assert sent["kwargs"]["trace_id"] == trace_for_run("index_changes", "run-1")


def test_a_dead_task_without_an_exception_still_alerts(monkeypatch):
    """맥락의 모양이 바뀐 날 **알림이 통째로 사라지는** 쪽이 더 나쁘다."""
    sent: list[str] = []
    monkeypatch.setattr(
        "scripts.orchestration.notifications.notify",
        lambda *args, **kwargs: sent.append(args[1]) or Delivery.SENT,
    )

    crash_alert(WebhookTarget(url="https://x.invalid"), logging.getLogger("t"))({})

    assert sent, "예외를 못 꺼냈다는 이유로 아무것도 보내지 않았다"


def test_the_reason_and_the_report_go_together(monkeypatch):
    """사유 한 줄이 **맨 앞**에 와야 한다 — 평문 한 줄이 그것을 집어 간다."""
    sent: dict[str, object] = {}
    monkeypatch.setattr(
        "scripts.orchestration.notifications.notify",
        lambda target, title, lines, severity=None, **kwargs: (
            sent.update(lines=lines) or Delivery.SENT
        ),
    )
    report = index_failure_report({"exit_code": 1, "stderr": "ValueError: x"})

    with pytest.raises(RuntimeError):
        fail_with_alert(
            WebhookTarget(url="https://x.invalid"),
            "색인 회차 실패",
            "색인 실행이 종료 코드 1로 끝났다",
            logging.getLogger("t"),
            report=report,
            trace_id="index_changes-abc",
        )

    assert sent["lines"][0] == "색인 실행이 종료 코드 1로 끝났다"
    assert any("ValueError: x" in line for line in sent["lines"])


# ---------------------------------------------------------------------------
# 화면이 보는 자리에도 같은 것이 남는가
#
# 오케스트레이터 화면과 기계의 컨테이너 로그는 **작업 로그만** 보여 준다. 전문을 알림에만
# 실으면 화면을 보는 사람은 "종료 코드 1로 끝났다"까지만 읽는다. 실제로 색인 회차가 아홉 번
# 실패하는 동안 화면에는 사유가 한 줄도 없었고, 진짜 사유는 알림 첨부에만 있었다.
# ---------------------------------------------------------------------------
class _Captured(logging.Handler):
    """남긴 글을 그대로 모으는 처리기 — 화면이 읽는 것과 같은 글이다."""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def _logger_with_capture(name: str) -> tuple[logging.Logger, _Captured]:
    made = logging.getLogger(name)
    made.handlers.clear()
    made.setLevel(logging.DEBUG)
    handler = _Captured()
    made.addHandler(handler)
    made.propagate = False
    return made, handler


def test_the_whole_reason_is_written_to_the_task_log(monkeypatch):
    """알림이 들고 가는 전문이 **작업 로그에도** 있어야 화면만 보는 사람이 사유에 닿는다."""
    monkeypatch.setattr(
        "scripts.orchestration.notifications.notify", lambda *args, **kwargs: Delivery.SENT
    )
    logger, captured = _logger_with_capture("t.screen")
    report = index_failure_report(
        {
            "exit_code": 1,
            "command": "sudo docker compose run --rm sync-worker python scripts/run_search_sync.py",
            "stderr": "bash: line 1: cd: /home/other/rag-pilot: Permission denied",
        }
    )

    with pytest.raises(RuntimeError):
        fail_with_alert(
            WebhookTarget(url="https://x.invalid"),
            "색인 회차 실패",
            "색인 실행이 종료 코드 1로 끝났다",
            logger,
            report=report,
            trace_id="index_changes-abc",
        )

    written = "\n".join(record.getMessage() for record in captured.records)
    assert "Permission denied" in written, "화면에는 진짜 사유가 없다"
    assert "index_changes-abc" in written, "알림의 식별자로 이 자리를 찾을 수 없다"
    assert "색인 실행이 종료 코드 1로 끝났다" in written
    assert report is not None and report.signature in written
    # **사람이 손을 써야 하는 일**이다. 수준을 낮추면 운영 로그 설정에서 걸러질 수 있다.
    assert captured.records[-1].levelno >= logging.ERROR


def test_the_reason_is_one_block_not_many_lines(monkeypatch):
    """여러 기록으로 쪼개지면 로그 수집이 한 사고를 여러 사건으로 나눈다."""
    monkeypatch.setattr(
        "scripts.orchestration.notifications.notify", lambda *args, **kwargs: Delivery.SENT
    )
    logger, captured = _logger_with_capture("t.oneblock")

    with pytest.raises(RuntimeError):
        fail_with_alert(
            WebhookTarget(url="https://x.invalid"),
            "색인 회차 실패",
            "사유",
            logger,
            report=index_failure_report({"exit_code": 1, "stderr": "첫 줄\n둘째 줄"}),
            trace_id="t-1",
        )

    assert len(captured.records) == 1, "한 사고가 여러 기록으로 쪼개졌다"
    assert "둘째 줄" in captured.records[0].getMessage()


def test_a_dead_task_also_leaves_its_traceback_on_screen(monkeypatch):
    """작성 도구가 적어 주는 것은 **이 프로세스의 예외**다 — 추적 식별자는 거기 없다."""
    monkeypatch.setattr(
        "scripts.orchestration.notifications.notify", lambda *args, **kwargs: Delivery.SENT
    )
    logger, captured = _logger_with_capture("t.crash")

    def boom() -> None:
        raise ConnectionError("원격 접속이 끊겼다")

    try:
        boom()
    except ConnectionError as error:
        crash_alert(WebhookTarget(url="https://x.invalid"), logger)(
            {"task": "verify", "dag": "index_changes", "exception": error, "run_id": "run-1"}
        )

    written = "\n".join(record.getMessage() for record in captured.records)
    assert "Traceback" in written, "화면에 역추적이 없다"
    assert "원격 접속이 끊겼다" in written
    assert trace_for_run("index_changes", "run-1") in written


def test_without_a_report_the_screen_still_gets_the_reason(monkeypatch):
    """보고가 없는 자리(수집 이력 기록 실패 등)에서도 화면이 비지 않아야 한다."""
    monkeypatch.setattr(
        "scripts.orchestration.notifications.notify", lambda *args, **kwargs: Delivery.SENT
    )
    logger, captured = _logger_with_capture("t.plain")

    with pytest.raises(RuntimeError):
        fail_with_alert(
            WebhookTarget(url="https://x.invalid"), "수집 이력 기록 실패", "사유 한 줄", logger
        )

    assert "사유 한 줄" in captured.records[0].getMessage()


def test_the_screen_says_whether_the_alert_went_out(monkeypatch):
    """알림이 꺼져 있었는지 실패했는지가 화면에 남아야 한다 — 조용한 채널을 믿지 않게."""
    monkeypatch.setattr(
        "scripts.orchestration.notifications.notify", lambda *args, **kwargs: Delivery.DISABLED
    )
    logger, captured = _logger_with_capture("t.delivery")

    with pytest.raises(RuntimeError):
        fail_with_alert(WebhookTarget(url=""), "색인 회차 실패", "사유", logger)

    assert "disabled" in captured.records[0].getMessage()
