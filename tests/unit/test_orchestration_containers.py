"""
수집을 컨테이너로 돌리는 배선을 고정한다 — 오케스트레이터 없이 전부 확인한다.

**왜 여기서 다 보는가**: DAG 파일에는 배선만 있고 실제로 하는 일은 이 모듈에 있다. 그래서
오케스트레이터를 설치하지 않은 환경에서도 "소스마다 따로 돌리는가", "메모리 상한이 걸려 있는가",
"상한 초과를 다른 실패와 구별하는가"를 확인할 수 있다.

이 셋이 빠지면 조용히 나빠진다 — 수집은 계속 도는 것처럼 보이면서, 상한 없이 돌아 기계를 멈추거나
실패 원인을 가릴 수 없게 된다.
"""

from __future__ import annotations

import sys

import pytest

from scripts.orchestration.containers import (
    COLLECTOR_ENTRYPOINT,
    LIST_FLAG,
    OOM_EXIT_CODE,
    RESULT_PREFIX,
    CommandResult,
    ContainerSpec,
    SourceOutcome,
    build_command,
    collect_source,
    collected_count,
    empty_reason,
    failure_reason,
    list_sources,
    outcome_from_record,
    record_failure_reason,
    summarize,
    summarize_records,
)

SPEC = ContainerSpec(image="테스트이미지", memory_limit="400m", env_file=".env.test")


def _runner(result: CommandResult, calls: list[list[str]] | None = None):
    """정해진 결과를 돌려주고, 받은 명령을 기록하는 실행기."""

    def run(command):
        if calls is not None:
            calls.append(list(command))
        return result

    return run


# ---------------------------------------------------------------------------
# 명령의 모양 — 이 단언들이 메모리 보호를 지킨다
# ---------------------------------------------------------------------------
def test_the_command_carries_a_memory_limit():
    """상한이 빠지면 수집이 기계 전체 메모리를 먹는다 — 실제로 그렇게 기계가 멈춘 적이 있다."""
    command = build_command(SPEC, "python", "x.py")

    assert "--memory=400m" in command


def test_the_command_forbids_swap():
    """상한만 걸고 스왑을 열어 두면, 상한에 걸린 수집이 스왑으로 흘러 디스크를 때리며 기계를
    느리게 만든다 — 과거 사고의 증상이 정확히 그것이었다."""
    command = build_command(SPEC, "python", "x.py")

    assert "--memory-swap=400m" in command


def test_the_container_is_removed_after_the_run():
    """남겨 두면 실행마다 컨테이너가 쌓여 디스크를 채운다."""
    assert "--rm" in build_command(SPEC, "python", "x.py")


def test_the_command_passes_the_environment_file_and_image():
    command = build_command(SPEC, "python", "x.py")

    assert command[:2] == ["docker", "run"]
    assert "--env-file" in command
    assert command[command.index("--env-file") + 1] == ".env.test"
    assert "테스트이미지" in command


def test_arguments_come_after_the_image():
    """이미지보다 앞에 두면 docker가 그것을 자기 옵션으로 읽는다."""
    command = build_command(SPEC, "python", "x.py", "--flag")

    assert command[command.index("테스트이미지") + 1 :] == ["python", "x.py", "--flag"]


# ---------------------------------------------------------------------------
# 소스 목록
# ---------------------------------------------------------------------------
def test_the_source_list_comes_from_the_container():
    """목록의 단일 출처가 이미지 안의 코드다 — 양쪽에서 각자 읽으면 목록이 갈라질 수 있다."""
    calls: list[list[str]] = []
    runner = _runner(CommandResult(0, "alpha\nbeta\n"), calls)

    assert list_sources(SPEC, runner=runner) == ["alpha", "beta"]
    assert calls[0][-len(COLLECTOR_ENTRYPOINT) - 1 :] == [*COLLECTOR_ENTRYPOINT, LIST_FLAG]


def test_blank_lines_in_the_list_are_ignored():
    runner = _runner(CommandResult(0, "alpha\n\n  \nbeta\n"))

    assert list_sources(SPEC, runner=runner) == ["alpha", "beta"]


def test_an_empty_source_list_is_a_failure():
    """성공으로 넘기면 그날 수집이 통째로 비어도 아무 소리가 나지 않는다."""
    runner = _runner(CommandResult(0, "\n"))

    with pytest.raises(RuntimeError, match="소스가 없다"):
        list_sources(SPEC, runner=runner)


def test_a_failing_list_command_is_a_failure():
    runner = _runner(CommandResult(1, ""))

    with pytest.raises(RuntimeError, match="목록을 얻지 못했다"):
        list_sources(SPEC, runner=runner)


# ---------------------------------------------------------------------------
# 소스 하나
# ---------------------------------------------------------------------------
def test_each_source_runs_in_its_own_container():
    """소스 이름이 명령에 들어가고, 한 번에 하나만 돈다."""
    calls: list[list[str]] = []
    collect_source(SPEC, "alpha", runner=_runner(CommandResult(0, ""), calls))

    assert calls[0][-1] == "alpha"
    assert len(calls) == 1


def test_a_failing_source_is_returned_not_raised():
    """예외로 바꾸면 한 소스의 실패가 나머지 소스의 결과까지 가져간다."""
    outcome = collect_source(SPEC, "alpha", runner=_runner(CommandResult(1, "")))

    assert outcome.ok is False
    assert outcome.out_of_memory is False


def test_the_memory_kill_code_is_the_one_the_kernel_actually_uses():
    """값 자체를 고정한다.

    다른 테스트는 이 상수를 **가져다 쓰므로**, 값이 바뀌어도 함께 바뀌어 통과한다(실제로 값을
    바꿔 보니 전부 통과했다). 그러면 컨테이너가 상한에 걸려 죽어도 평범한 실패로 분류되고,
    "메모리를 더 줘야 하는 상황"이 로그 어디에도 나타나지 않는다.

    137은 128 + SIGKILL(9)이다 — 커널이 컨테이너를 죽일 때 셸이 보고하는 값이고, 지금 셸
    스크립트도 같은 값으로 판정한다.
    """
    assert OOM_EXIT_CODE == 137


def test_a_memory_kill_is_distinguished_from_other_failures():
    """원인이 다르고 손 쓸 곳이 다르다 — 섞어 두면 사람이 로그를 열어 봐야 한다."""
    outcome = collect_source(SPEC, "alpha", runner=_runner(CommandResult(OOM_EXIT_CODE, "")))

    assert outcome.ok is False
    assert outcome.out_of_memory is True


def test_a_successful_source_is_marked_ok():
    outcome = collect_source(SPEC, "alpha", runner=_runner(CommandResult(0, "")))

    assert outcome.ok is True
    assert outcome.as_record() == {
        "source": "alpha",
        "exit_code": 0,
        "ok": True,
        "out_of_memory": False,
        # 수집 진입점이 건수를 말하지 않았으므로 **모름**이다. 0이 아니다 — 둘은 다른 사실이다.
        "collected": None,
        "status": None,
        "failed_items": 0,
        "deferred_items": 0,
        "quality_issues": [],
        # 성공한 소스는 출력을 들고 나가지 않는다 — 수치가 이미 말해 준다. 열세 소스의 출력을
        # 전부 작업 사이로 나르면 그 값이 회차마다 오케스트레이터 저장소에 쌓인다.
        "output": "",
    }


# ---------------------------------------------------------------------------
# 요약
# ---------------------------------------------------------------------------
def test_the_summary_names_the_failed_sources():
    """숫자만 남기면 어느 것이 실패했는지 보이지 않아, 다시 돌릴 대상을 사람이 찾아야 한다."""
    summary = summarize(
        [
            SourceOutcome("alpha", 0),
            SourceOutcome("beta", 1),
            SourceOutcome("gamma", OOM_EXIT_CODE),
        ]
    )

    assert summary["total"] == 3
    assert summary["succeeded"] == 1
    assert summary["failed_sources"] == ["beta", "gamma"]
    assert summary["out_of_memory_sources"] == ["gamma"]


def test_a_fully_successful_run_has_no_failed_sources():
    summary = summarize([SourceOutcome("alpha", 0), SourceOutcome("beta", 0)])

    assert summary["failed_sources"] == []
    assert summary["succeeded"] == 2


def test_the_summary_keeps_every_source():
    """일부만 담으면 "돌지 않은 소스"와 "성공한 소스"를 가릴 수 없다."""
    summary = summarize([SourceOutcome("alpha", 0), SourceOutcome("beta", 1)])

    assert [row["source"] for row in summary["sources"]] == ["alpha", "beta"]  # type: ignore[index]


# ---------------------------------------------------------------------------
# 실제 실행기
# ---------------------------------------------------------------------------
def test_the_real_runner_does_not_raise_on_a_failing_command():
    """종료 코드로 예외를 던지면 수집 실패가 기록될 기회를 잃는다."""
    from scripts.orchestration.containers import run_subprocess

    # 자식이 **바이트를 직접** 쓴다. `print`로 쓰면 자식이 자기 로케일로 부호화하므로 이 테스트가
    # 기계에 따라 다른 것을 검증하게 된다 — 여기서 보려는 것은 우리 쪽 해독이다.
    result = run_subprocess(
        [
            sys.executable,
            "-c",
            "import sys; sys.stdout.buffer.write('나왔다'.encode()); sys.exit(3)",
        ]
    )

    assert result.exit_code == 3
    assert "나왔다" in result.stdout


def test_the_real_runner_survives_undecodable_output():
    """글자 하나 때문에 수집 결과를 잃는 것보다, 그 글자만 대체 문자로 남는 쪽이 낫다.

    로케일이 UTF-8이 아닌 기계에서 해독이 터지면 **수집은 끝났는데 결과를 읽지 못하는** 상태가
    된다. 그 상태를 만들지 않는 것을 고정한다.
    """
    from scripts.orchestration.containers import run_subprocess

    result = run_subprocess(
        [sys.executable, "-c", r"import sys; sys.stdout.buffer.write(b'\xff\xfe'); sys.exit(0)"]
    )

    assert result.exit_code == 0
    assert result.stdout  # 터지지 않고 무언가로 해독됐다


# ---------------------------------------------------------------------------
# 작업 사이로 넘어온 값 되돌리기
#
# 작업 경계를 넘으면 타입이 지워진다. 확인 없이 변환하면 모양이 어긋났을 때 요약이 조용히 틀린
# 숫자를 말한다 — 종료 코드가 글자로 오면 실패가 성공으로 세어질 수 있다.
# ---------------------------------------------------------------------------
def test_a_record_round_trips_back_into_an_outcome():
    from scripts.orchestration.containers import outcome_from_record

    original = SourceOutcome("alpha", OOM_EXIT_CODE)

    assert outcome_from_record(original.as_record()) == original


@pytest.mark.parametrize(
    "record",
    [
        {"source": "alpha"},
        {"exit_code": 0},
        {"source": 1, "exit_code": 0},
        {"source": "alpha", "exit_code": "0"},
        {"source": "alpha", "exit_code": None},
    ],
)
def test_a_malformed_record_is_refused(record):
    from scripts.orchestration.containers import outcome_from_record

    with pytest.raises(ValueError, match="모양이 맞지 않다"):
        outcome_from_record(record)


def test_a_boolean_is_not_an_exit_code():
    """파이썬에서 참·거짓은 정수이기도 하다 — 걸러내지 않으면 `True`가 종료 코드 1이 된다."""
    from scripts.orchestration.containers import outcome_from_record

    with pytest.raises(ValueError, match="모양이 맞지 않다"):
        outcome_from_record({"source": "alpha", "exit_code": True})


def test_records_summarize_without_the_caller_converting():
    """배선이 직접 변환하면 그 변환은 테스트도 타입 검사도 받지 못한다."""
    from scripts.orchestration.containers import summarize_records

    summary = summarize_records(
        [SourceOutcome("alpha", 0).as_record(), SourceOutcome("beta", 1).as_record()]
    )

    assert summary["failed_sources"] == ["beta"]


# ---------------------------------------------------------------------------
# 회차 판정 — 실패가 반드시 드러나야 한다
#
# 이 판정이 없으면 소스가 전부 실패해도, 한 건도 수집하지 못해도 화면이 초록이다. 실제로 그
# 상태였고 열세 소스가 전부 실패해도 신호가 없었다.
# ---------------------------------------------------------------------------
def test_a_clean_run_has_no_failure_reason():
    from scripts.orchestration.containers import failure_reason

    summary = summarize([SourceOutcome("alpha", 0), SourceOutcome("beta", 0)])

    assert failure_reason(summary) is None


def test_a_run_with_no_sources_is_a_failure():
    """소스 목록을 얻지 못한 날에도 초록이면, 그날 수집이 통째로 비어도 아무 소리가 나지 않는다."""
    from scripts.orchestration.containers import failure_reason

    assert "수집한 소스가 없다" in (failure_reason(summarize([])) or "")


@pytest.mark.parametrize("summary", [{}, {"total": 0}, {"total": "3"}, {"total": None}])
def test_a_malformed_summary_is_a_failure(summary):
    """모양이 어긋난 요약을 성공으로 읽으면 빈 회차가 완료로 남는다."""
    from scripts.orchestration.containers import failure_reason

    assert failure_reason(summary) is not None


def test_a_failed_source_makes_the_run_fail_and_is_named():
    """이름이 빠지면 다시 돌릴 대상을 사람이 찾아야 한다."""
    from scripts.orchestration.containers import failure_reason

    reason = failure_reason(summarize([SourceOutcome("alpha", 0), SourceOutcome("beta", 1)]))

    assert reason is not None and "beta" in reason


# ---------------------------------------------------------------------------
# 실패 사유가 밖으로 나가는가
# ---------------------------------------------------------------------------
def test_a_failing_source_reports_its_reason(capsys):
    """사유를 담아 두기만 하면 "실패했다"만 남고 왜 실패했는지가 사라진다."""
    runner = _runner(CommandResult(1, "", "대상 사이트가 응답하지 않았다"))

    collect_source(SPEC, "alpha", runner=runner)

    assert "대상 사이트가 응답하지 않았다" in capsys.readouterr().err


def test_a_successful_source_also_reports_what_it_collected(capsys):
    """성공한 수집의 출력을 버리면 **0건을 가져온 소스가 성공과 구별되지 않는다.**

    수집기는 몇 건을 가져왔는지를 그 출력에 적는다. 실제로 열세 소스 중 둘이 한 건도 가져오지
    않았는데 화면이 전부 초록이었고 이력에도 "완료"만 남았다 — 실제로 돌려 보고서야 드러났다.
    """
    collect_source(SPEC, "alpha", runner=_runner(CommandResult(0, "[alpha] 0건 수집 완료", "")))

    assert "0건 수집 완료" in capsys.readouterr().err


def test_a_warning_on_one_stream_does_not_hide_the_other(capsys):
    """한쪽이 있을 때 다른 쪽을 버리면, 경고 한 줄 때문에 **건수가 사라진다.**"""
    runner = _runner(CommandResult(0, "[alpha] 12건 수집 완료", "경고: 인덱스 권한 없음"))

    collect_source(SPEC, "alpha", runner=runner)
    err = capsys.readouterr().err

    assert "12건 수집 완료" in err
    assert "경고: 인덱스 권한 없음" in err


def test_a_failing_record_is_reported_but_does_not_raise(capsys):
    """예외로 올리면 이미 끝난 수집이 실패로 기록된다. 조용히 넘기면 저장소가 죽어도 모른다."""
    from scripts.orchestration.containers import record_summary

    result = record_summary(
        SPEC, {"total": 1}, runner=_runner(CommandResult(1, "", "저장소에 닿지 못했다"))
    )

    assert result.exit_code == 1
    assert "저장소에 닿지 못했다" in capsys.readouterr().err


def test_the_record_command_targets_the_record_entrypoint():
    from scripts.orchestration.containers import RECORD_ENTRYPOINT, record_summary

    calls: list[list[str]] = []
    record_summary(SPEC, {"total": 1}, runner=_runner(CommandResult(0, "", ""), calls))

    assert RECORD_ENTRYPOINT in calls[0]
    assert RECORD_ENTRYPOINT == "scripts/record_pipeline_run.py"


def test_the_collector_entrypoint_is_the_real_path():
    """상수를 가져다 비교하는 테스트는 값이 바뀌어도 함께 바뀌어 통과한다 — 실제 값을 고정한다.
    틀리면 컨테이너가 수집기 대신 다른 스크립트를 실행한다."""
    assert COLLECTOR_ENTRYPOINT == ("python", "scripts/run_collectors.py")
    assert LIST_FLAG == "--list"


# ---------------------------------------------------------------------------
# 목록 통로는 소스 이름만 나른다
# ---------------------------------------------------------------------------
def test_a_diagnostic_line_in_the_list_channel_is_refused():
    """진단이 같은 통로로 오면 그 글의 낱말이 **소스 이름이 된다.**

    실제로 그 상태였다 — 키가 빠진 환경에서 `[collectors] SKIP bokjiro: ... 없음`이 표준 출력에
    섞였고, 수집 루프가 그것을 소스로 읽었다. 걸러내지 않고 거절한다: 걸러내면 통로가
    더럽혀진 사실 자체가 사라지고, 소스 하나가 조용히 빠진 수집은 성공한 수집처럼 보인다.
    """
    stdout = "linkareer\n[collectors] SKIP bokjiro: DATA_GO_KR_SERVICE_KEY_DECODING 없음\nallcon\n"

    with pytest.raises(RuntimeError, match="이름이 아닌 것"):
        list_sources(SPEC, runner=lambda command: CommandResult(exit_code=0, stdout=stdout))


def test_real_source_names_pass_the_shape_check():
    """실제로 쓰는 이름들이 거절되면 수집이 통째로 멈춘다 — 밑줄이 들어간 이름이 여럿 있다."""
    names = ["linkareer", "data_go_kr", "linkareer_activity", "lh_apply", "allforyoung"]

    assert (
        list_sources(
            SPEC,
            runner=lambda command: CommandResult(exit_code=0, stdout="\n".join(names) + "\n"),
        )
        == names
    )


# ---------------------------------------------------------------------------
# 몇 건을 가져왔는가 — 0건이 성공과 구별되어야 한다
# ---------------------------------------------------------------------------
def _result_line(source: str, common: int) -> str:
    import json as _json

    return RESULT_PREFIX + _json.dumps({"source": source, "raw": common, "common": common})


def test_the_count_is_read_from_the_machine_readable_line():
    """건수가 사람이 읽는 글에만 있던 탓에 **0건이 성공과 구별되지 않았다.**"""
    runner = _runner(CommandResult(0, f"[alpha] 7건 수집 완료\n{_result_line('alpha', 7)}\n", ""))

    assert collect_source(SPEC, "alpha", runner=runner).collected == 7


def test_a_zero_count_is_not_the_same_as_an_unknown_count():
    """모름을 0으로 바꾸면, 진입점이 그 줄을 내보내지 않게 된 날 **모든 소스가 0건으로 보인다.**"""
    said_zero = _runner(CommandResult(0, _result_line("alpha", 0) + "\n", ""))
    said_nothing = _runner(CommandResult(0, "[alpha] 수집 완료\n", ""))

    assert collect_source(SPEC, "alpha", runner=said_zero).collected == 0
    assert collect_source(SPEC, "alpha", runner=said_nothing).collected is None


def test_a_human_line_is_not_parsed_as_the_count():
    """사람용 글을 해석하면 그 글이 바뀔 때 조용히 0을 읽는다."""
    runner = _runner(
        CommandResult(0, "[run_collectors] alpha: raw 9건, common 9건 적재 완료\n", "")
    )

    assert collect_source(SPEC, "alpha", runner=runner).collected is None


def test_a_broken_result_line_yields_an_unknown_count():
    runner = _runner(CommandResult(0, "[run_collectors] result {깨진\n", ""))

    assert collect_source(SPEC, "alpha", runner=runner).collected is None


def test_the_last_result_line_wins():
    stdout = _result_line("alpha", 1) + "\n경고: 무언가\n" + _result_line("alpha", 5) + "\n"

    assert collected_count(stdout) == 5


def test_an_empty_source_is_listed_in_the_summary():
    outcomes = [
        SourceOutcome(source="alpha", exit_code=0, collected=7),
        SourceOutcome(source="beta", exit_code=0, collected=0),
        SourceOutcome(source="gamma", exit_code=1, collected=0),
    ]

    summary = summarize(outcomes)

    # 실패한 소스는 0건 목록에 넣지 않는다 — 그 소스의 사유는 실패 쪽에 있다.
    assert summary["empty_sources"] == ["beta"]
    assert summary["failed_sources"] == ["gamma"]


def test_an_unknown_count_is_not_listed_as_empty():
    summary = summarize([SourceOutcome(source="alpha", exit_code=0, collected=None)])

    assert summary["empty_sources"] == []


def test_an_empty_source_is_a_warning_not_a_failure():
    """새 공고가 없는 회차는 정상이다 — 빨간불로 두면 매일 실패가 와서 알림을 무시하게 된다."""
    summary = summarize([SourceOutcome(source="beta", exit_code=0, collected=0)])

    assert failure_reason(summary) in (None, "")
    assert "beta" in empty_reason(summary)


def test_no_empty_source_leaves_no_warning():
    assert empty_reason(summarize([SourceOutcome(source="a", exit_code=0, collected=3)])) == ""


def test_the_count_survives_the_record_round_trip():
    """작업 사이로 넘어갈 때 건수가 사라지면 요약이 0건을 말할 수 없다."""
    record = SourceOutcome(source="beta", exit_code=0, collected=0).as_record()

    assert summarize_records([record])["empty_sources"] == ["beta"]


def test_a_count_that_is_not_an_integer_is_refused():
    """모양이 어긋난 건수를 모름으로 바꾸면 **경고가 조용히 사라진다.**"""
    with pytest.raises(ValueError, match="건수가 정수가 아니다"):
        outcome_from_record({"source": "beta", "exit_code": 0, "collected": "영"})


# ---------------------------------------------------------------------------
# 이력을 남기지 못한 회차는 **초록으로 끝나지 않는다**
# ---------------------------------------------------------------------------
def test_a_failed_history_write_is_a_failure():
    """**기록 실패는 다른 어느 수치도 바꾸지 않는다** — 수집은 이미 끝났기 때문이다.

    저장소가 죽은 날 이력에 아무것도 남지 않는데 회차는 초록이고 대시보드는 낡은 값을 보여
    준다. 그 상태는 화면에서 수집이 멈춘 것과 구별되지 않는다.
    """
    summary = {**summarize([SourceOutcome(source="a", exit_code=0, collected=3)])}
    summary["record_exit_code"] = 1

    assert "이력을 남기지 못했다" in record_failure_reason(summary)


def test_a_successful_history_write_is_not_a_failure():
    summary = {**summarize([SourceOutcome(source="a", exit_code=0, collected=3)])}
    summary["record_exit_code"] = 0

    assert record_failure_reason(summary) == ""


def test_a_summary_without_the_record_result_is_not_a_failure():
    """기록 결과를 싣지 않는 경로(기존 호출)가 남아도 거짓 빨간불을 만들지 않는다."""
    assert record_failure_reason(summarize([])) == ""


def test_a_source_without_a_result_counts_as_failed():
    """작업이 죽으면 결과가 남지 않는다. 사라진 소스를 세지 않으면 회차가 초록이 된다."""
    from scripts.orchestration.containers import failure_reason, summarize_records

    records = [{"source": "alpha", "exit_code": 0}, None]
    summary = summarize_records(records, expected=["alpha", "beta"])

    assert summary["failed_sources"] == ["beta"]
    assert "beta" in (failure_reason(summary) or "")


def test_the_round_id_is_carried_for_idempotent_recording():
    from scripts.orchestration.containers import summarize_records

    summary = summarize_records([{"source": "alpha", "exit_code": 0}], round_id="scheduled__x")

    assert summary["round_id"] == "scheduled__x"


def test_a_partial_source_warns_but_does_not_fail():
    from scripts.orchestration.containers import failure_reason, summarize_records, warning_reasons

    record = {"source": "alpha", "exit_code": 0, "collected": 3, "status": "PARTIAL"}
    summary = summarize_records([record])

    assert failure_reason(summary) is None
    assert any("alpha" in reason for reason in warning_reasons(summary))


def test_the_container_limits_its_own_time():
    """작업 프로세스가 죽어도 원격 컨테이너는 돈다. 스스로 끝나야 다음 소스와 겹치지 않는다."""
    from scripts.orchestration.containers import ContainerSpec, build_command

    spec = ContainerSpec(image="img", memory_limit="1m", env_file="e", time_limit_seconds=90)
    command = build_command(spec, "python", "x.py")

    assert command[command.index("img") + 1 :] == ["timeout", "-k", "30", "90", "python", "x.py"]


def test_the_result_line_carries_status_and_counts():
    from scripts.orchestration.containers import (
        CommandResult,
        ContainerSpec,
        collect_source,
    )

    line = (
        '[run_collectors] result {"source": "a", "raw": 2, "common": 2, '
        '"status": "PARTIAL", "failed": 1, "deferred": 5}'
    )
    spec = ContainerSpec(image="img", memory_limit="1m", env_file="e")

    outcome = collect_source(spec, "a", runner=lambda _: CommandResult(0, line, ""))

    assert (outcome.status, outcome.failed_items, outcome.deferred_items) == ("PARTIAL", 1, 5)


def test_a_batch_container_leaves_its_log_on_the_machine():
    """`--rm`은 컨테이너가 끝나면 그 **로그까지** 지운다.

    알림에 실리는 것은 요약과 역추적이고, 그 사이의 출력 — 어느 소재를 왜 건너뛰었는지, 몇
    건에서 느려졌는지 — 은 사라졌다. 사람이 사흘 뒤에 "그날 무슨 일이 있었나"를 물으면 답할
    자리가 없었다. 발행 회차는 이미 journald로 보내고 있었고(`deploy/n8n/run-round.sh`),
    나머지 회차만 빠져 있었다.
    """
    command = build_command(SPEC, "python", "x.py")

    assert "--log-driver" in command
    assert command[command.index("--log-driver") + 1] == "journald"


def test_each_round_can_be_sifted_out_of_the_machines_log():
    """꼬리표가 없으면 모든 회차의 줄이 한 덩어리로 섞인다 — 그러면 기계에 로그가 남아도
    읽는 사람이 무엇을 거를지 알 수 없다."""
    spec = ContainerSpec(
        image="asia-northeast3-docker.pkg.dev/p/r/taco-infocroll-api:abc123",
        memory_limit="400m",
        env_file=".env.test",
    )
    command = build_command(spec, "python", "x.py")

    tag = command[command.index("--log-opt") + 1]

    assert tag == "tag=taco-infocroll-api", "등록소 주소나 판이 꼬리표에 섞였다"


def test_the_log_tag_never_comes_out_empty():
    """비면 그 회차의 줄만 조용히 섞인다 — 가장 찾기 어려운 고장이다."""
    spec = ContainerSpec(image="taco:latest", memory_limit="1m", env_file="e")

    command = build_command(spec, "python", "x.py")
    tag = command[command.index("--log-opt") + 1]

    assert tag.startswith("tag=") and len(tag) > len("tag=")
