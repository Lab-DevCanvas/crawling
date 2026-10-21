"""색인 회차를 돌리는 쪽의 계약.

이 모듈이 틀리면 **색인이 안 돌아도 화면이 초록**이거나, 같은 실패가 두 번 세어져 공고가
설계보다 빨리 포기 상태에 닿는다. 둘 다 밖에서 보이지 않으므로 여기서 고정한다.
"""

import pytest

from scripts.orchestration.containers import CommandResult
from scripts.orchestration.indexing import (
    BUDGET_FLAG,
    SUMMARY_KEYS,
    SYNC_ENTRYPOINT,
    ComposeTarget,
    MalformedSummary,
    RemoteHost,
    build_index_command,
    build_index_shell,
    build_remote_command,
    drain_index,
    index_failure_reason,
    is_drained,
    parse_summary,
    pending_reason,
)

HOST = RemoteHost(project="proj", zone="zone-a", name="vm-1")
TARGET = ComposeTarget(
    directory="/srv/pilot",
    compose_file="compose.yml",
    project_name="pilot",
    env_files=(".env.one", ".env.two"),
    service="worker",
    profile="sync",
)


def _summary(**values):
    base = dict.fromkeys(SUMMARY_KEYS, 0)
    base.update(values)
    return base


def _output(**values):
    import json

    return CommandResult(exit_code=0, stdout=json.dumps(_summary(**values)) + "\n")


# ---------------------------------------------------------------------------
# 진입점과 인자는 **실제 값**으로 고정한다
# ---------------------------------------------------------------------------
def test_the_entrypoint_runs_a_single_pass():
    """한 회차 모드가 빠지면 작업이 **끝나지 않는다** — 상시 워커가 되고 다음 회차를 막는다.

    값을 자기 자신과 비교하면 바꿔도 통과하므로 글자를 적어 고정한다.
    """
    assert SYNC_ENTRYPOINT == ("python", "scripts/run_search_sync.py", "--once")
    assert BUDGET_FLAG == "--max-new-per-day"


def test_the_shell_command_carries_everything_the_remote_machine_needs():
    shell = build_index_shell(TARGET, max_new_per_day=7)

    assert shell.startswith("cd /srv/pilot && ")
    assert "--env-file .env.one --env-file .env.two" in shell
    assert "-f compose.yml" in shell
    assert "-p pilot" in shell
    assert "--profile sync" in shell
    assert "run --rm --no-deps worker" in shell
    assert "python scripts/run_search_sync.py --once --max-new-per-day 7" in shell


def test_the_container_is_removed_and_dependencies_are_not_started():
    """`--rm`이 빠지면 회차마다 컨테이너가 남아 기계의 디스크를 먹는다.

    `--no-deps`가 빠지면 이미 떠 있는 저장소와 API를 다시 만들려 한다 — 검색이 끊긴다.
    """
    shell = build_index_shell(TARGET, max_new_per_day=1)

    assert "--rm" in shell
    assert "--no-deps" in shell


def test_the_remote_command_names_the_machine_and_does_not_carry_a_key():
    """접속 자격을 이 저장소가 들고 있으면 **저장소가 비밀을 쥐게 된다.**"""
    command = build_remote_command(HOST, "echo hi")

    assert command[:3] == ["gcloud", "compute", "ssh"]
    assert "--project=proj" in command
    assert "--zone=zone-a" in command
    assert "vm-1" in command
    assert command[-1] == "--command=echo hi"
    assert not any("-i" == part or part.endswith(".pem") for part in command)


def test_the_full_command_puts_the_shell_inside_the_remote_call():
    command = build_index_command(HOST, TARGET, max_new_per_day=3)

    assert command[-1].startswith("--command=cd /srv/pilot && ")
    assert "--max-new-per-day 3" in command[-1]


# ---------------------------------------------------------------------------
# 요약을 읽지 못한 것과 "변경이 없었다"는 **다른 것**이다
# ---------------------------------------------------------------------------
def test_a_summary_is_read_from_the_output():
    summary = parse_summary(_output(received=2, done=2, embedded=5))

    assert summary == _summary(received=2, done=2, embedded=5)


def test_the_last_summary_line_wins():
    """읽기 전용 원장 계정은 기동 때 권한 경고를 남긴다 — 첫 줄을 읽으면 그것을 요약으로 본다."""
    summary = '{"received": 1, "done": 1, "failed": 0, "embedded": 1, "reused": 0}'
    noise = "경고: 인덱스 생성 권한이 없습니다"
    noisy = CommandResult(exit_code=0, stdout=noise + "\n" + summary + "\n")

    assert parse_summary(noisy)["done"] == 1


def test_output_without_a_summary_is_refused():
    """빈 요약으로 돌려주면 "변경 없음"과 "회차가 실패함"이 같은 모양이 된다."""
    with pytest.raises(MalformedSummary, match="내놓지 않았다"):
        parse_summary(CommandResult(exit_code=0, stdout="아무 말도 없음\n"))


def test_a_summary_missing_a_number_is_refused():
    with pytest.raises(MalformedSummary, match="빠진 수치"):
        parse_summary(CommandResult(exit_code=0, stdout='{"received": 1}\n'))


def test_a_summary_whose_number_is_not_a_number_is_refused():
    with pytest.raises(MalformedSummary, match="빠진 수치"):
        parse_summary(
            CommandResult(
                exit_code=0,
                stdout='{"received": "많음", "done": 0, "failed": 0, "embedded": 0, "reused": 0}\n',
            )
        )


def test_broken_json_does_not_stop_an_earlier_valid_summary_from_being_read():
    stdout = '{"received": 1, "done": 1, "failed": 0, "embedded": 0, "reused": 1}\n{깨진\n'

    assert parse_summary(CommandResult(exit_code=0, stdout=stdout))["reused"] == 1


def test_a_json_value_that_is_not_an_object_is_skipped():
    stdout = '[1, 2]\n{"received": 0, "done": 1, "failed": 0, "embedded": 0, "reused": 0}\n'

    assert parse_summary(CommandResult(exit_code=0, stdout=stdout))["done"] == 1


# ---------------------------------------------------------------------------
# 큐를 비울 때까지 돌리되, 끝나지 않는 작업이 되지는 않는다
# ---------------------------------------------------------------------------
def test_an_empty_round_is_drained():
    assert is_drained(_summary()) is True


def test_a_round_that_did_anything_is_not_drained():
    assert is_drained(_summary(received=1)) is False
    assert is_drained(_summary(done=1)) is False
    assert is_drained(_summary(failed=1)) is False


def test_reuse_alone_does_not_keep_the_loop_going():
    """재사용 수치는 그 회차에 **할 일이 있었는지**를 말하지 않는다 — 끝낸 작업이 그것을 말한다."""
    assert is_drained(_summary(reused=3)) is True


def test_passes_repeat_until_the_queue_is_empty():
    """한 회차가 처리하는 건수에 상한이 있어, 한 번만 돌리면 **큐가 남은 채로 초록**이 된다."""
    outputs = [_output(received=10, done=10), _output(done=4), _output()]
    calls = []

    def runner(command):
        calls.append(command)
        return outputs[len(calls) - 1]

    outcome = drain_index(HOST, TARGET, max_new_per_day=5, max_passes=9, runner=runner)

    assert outcome.passes == 3
    assert outcome.summary["done"] == 14
    assert outcome.summary["received"] == 10
    assert outcome.exhausted is False


def test_the_pass_limit_stops_the_loop_and_says_so():
    """변경이 계속 들어오면 이 작업이 끝나지 않고, **끝나지 않는 작업은 실패로 보이지 않는다.**"""

    def runner(command):
        return _output(received=10, done=10)

    outcome = drain_index(HOST, TARGET, max_new_per_day=5, max_passes=3, runner=runner)

    assert outcome.passes == 3
    assert outcome.exhausted is True
    assert outcome.exit_code == 0


def test_a_pass_limit_below_one_is_refused():
    with pytest.raises(ValueError, match="1 이상"):
        drain_index(HOST, TARGET, max_new_per_day=5, max_passes=0, runner=lambda c: _output())


def test_a_failed_run_stops_the_loop_and_keeps_what_was_done():
    """몇 건을 처리한 뒤 끊긴 것과 한 건도 못 한 것은 다른 상황이다."""
    outputs = [
        _output(received=10, done=10),
        CommandResult(
            exit_code=255,
            stdout='{"received": 0, "done": 2, "failed": 0, "embedded": 0, "reused": 0}\n',
            stderr="접속 실패",
        ),
    ]
    calls = []

    def runner(command):
        calls.append(command)
        return outputs[len(calls) - 1]

    outcome = drain_index(HOST, TARGET, max_new_per_day=5, max_passes=9, runner=runner)

    assert outcome.exit_code == 255
    assert outcome.passes == 2
    assert outcome.summary["done"] == 12


def test_a_failed_run_without_a_readable_summary_still_reports_the_exit_code():
    def runner(command):
        return CommandResult(exit_code=1, stdout="", stderr="그런 기계가 없습니다")

    outcome = drain_index(HOST, TARGET, max_new_per_day=5, max_passes=2, runner=runner)

    assert outcome.exit_code == 1
    assert outcome.summary == _summary()


def test_the_same_command_is_used_for_every_pass():
    """회차마다 명령이 달라지면 무엇이 돌았는지 로그에서 읽을 수 없다."""
    outputs = [_output(done=1), _output()]
    seen = []

    def runner(command):
        seen.append(tuple(command))
        return outputs[len(seen) - 1]

    drain_index(HOST, TARGET, max_new_per_day=5, max_passes=4, runner=runner)

    assert len(set(seen)) == 1


def test_the_record_carries_the_numbers_and_the_loop_state():
    outcome = drain_index(
        HOST, TARGET, max_new_per_day=5, max_passes=2, runner=lambda c: _output(done=1)
    )
    record = outcome.as_record()

    assert set(SUMMARY_KEYS) <= set(record)
    assert record["passes"] == 2
    assert record["exhausted"] is True
    assert record["exit_code"] == 0


# ---------------------------------------------------------------------------
# 실패는 **빨간불이 되어야 한다**
# ---------------------------------------------------------------------------
def test_a_clean_round_is_not_a_failure():
    assert index_failure_reason({**_summary(done=3), "exit_code": 0, "exhausted": False}) == ""


def test_a_failed_job_is_a_failure():
    """색인 실패는 저장소에 남고 다음 시도가 예약되므로 **그 자체로는 아무것도 멈추지 않는다.**"""
    reason = index_failure_reason({**_summary(failed=2), "exit_code": 0})

    assert "2건" in reason


def test_a_nonzero_exit_code_is_a_failure():
    reason = index_failure_reason({**_summary(), "exit_code": 255})

    assert "255" in reason


def test_the_exit_code_is_reported_before_the_failed_count():
    """실행 자체가 실패한 것이 더 큰 사실이다 — 건수는 그 안에서 센 값이라 믿을 수 없다."""
    reason = index_failure_reason({**_summary(failed=1), "exit_code": 7})

    assert "7" in reason
    assert "1건" not in reason


def test_a_remaining_queue_is_a_warning_not_a_failure():
    """남은 것은 다음 회차가 이어서 할 일이다 — 빨간불로 바꾸면 사람이 신호를 무시하게 된다."""
    record = {**_summary(done=5), "exit_code": 0, "exhausted": True, "passes": 20}

    assert index_failure_reason(record) == ""
    assert "20" in pending_reason(record)


def test_a_drained_queue_leaves_no_warning():
    assert pending_reason({**_summary(), "exit_code": 0, "exhausted": False}) == ""
