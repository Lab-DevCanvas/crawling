"""색인 회차를 돌리는 쪽의 계약.

이 모듈이 틀리면 **색인이 안 돌아도 화면이 초록**이거나, 같은 실패가 두 번 세어져 공고가
설계보다 빨리 포기 상태에 닿는다. 둘 다 밖에서 보이지 않으므로 여기서 고정한다.
"""

import json

import pytest

from scripts.orchestration.containers import CommandResult
from scripts.orchestration.indexing import (
    ABANDONED_KEY,
    ABANDONED_TRUNCATED_KEY,
    BATCH_FLAG,
    BUDGET_FLAG,
    CHOICE_ENTRYPOINT,
    FAILURE_KEY,
    MAX_RECORDED_OUTPUT,
    REINDEX_BUDGET_FLAG,
    REINDEX_ENTRYPOINT,
    SUMMARY_KEYS,
    SYNC_ENTRYPOINT,
    TRUNCATED_KEY,
    ComposeTarget,
    MalformedSummary,
    RemoteHost,
    RoundChoiceUnresolved,
    build_choice_argv,
    build_index_argv,
    build_index_command,
    build_reindex_argv,
    build_worker_argv,
    declared_default_variant,
    drain_index,
    index_advisories,
    index_failure_reason,
    is_drained,
    parse_summary,
    pending_reason,
    reindex_all,
    reindex_failure_reason,
    resolve_round_choice,
    round_choice,
    worker_failure_reason,
)
from scripts.orchestration.remote import build_remote_command
from src.shared.config import CRAWLING_ROOT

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
    # 사유 표도 요약에 실린다 — 수치만 담으면 배선이 그 요약을 거절한다(그래야 사유가 조용히
    # 사라지지 않는다).
    base = {
        **dict.fromkeys(SUMMARY_KEYS, 0),
        FAILURE_KEY: [],
        TRUNCATED_KEY: 0,
        ABANDONED_KEY: [],
        ABANDONED_TRUNCATED_KEY: 0,
    }
    base.update(values)
    return base


def _summary_line(**values):
    """요약 한 줄(줄바꿈 포함). 손으로 적으면 키를 빠뜨리고, 그것이 결함을 가렸다."""
    import json

    return json.dumps(_summary(**values), ensure_ascii=False) + "\n"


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


def test_the_command_carries_everything_the_remote_machine_needs():
    """경로는 **절대 경로**다. 상대 경로는 부르는 프로세스의 작업 디렉터리에서 풀리고, 그
    자리는 `/`다 — 거기에는 환경파일도 묶음 파일도 없다."""
    argv = build_index_argv(TARGET, max_new_per_day=7)

    assert argv[:3] == ["sudo", "docker", "compose"]
    assert "--env-file" in argv
    assert [argv[index + 1] for index, token in enumerate(argv) if token == "--env-file"] == [
        "/srv/pilot/.env.one",
        "/srv/pilot/.env.two",
    ]
    assert argv[argv.index("-f") + 1] == "/srv/pilot/compose.yml"
    assert argv[argv.index("-p") + 1] == "pilot"
    assert argv[argv.index("--profile") + 1] == "sync"
    assert argv[argv.index("run") : argv.index("run") + 4] == ["run", "--rm", "--no-deps", "worker"]
    assert argv[-5:] == [
        "python",
        "scripts/run_search_sync.py",
        "--once",
        "--max-new-per-day",
        "7",
    ]


def test_the_command_does_not_change_the_working_directory():
    """**`cd`가 거절된다.** 원격 접속은 부르는 쪽 신원에서 파생된 사용자로 들어가고, 배포
    디렉터리의 부모가 그 사용자에게 닫혀 있다. 그 거절 하나가 색인 회차 아홉 번을 전부
    실패시켰다 — 그래서 디렉터리는 특권 명령의 인자로만 등장한다.
    """
    for argv in (
        build_index_argv(TARGET, max_new_per_day=1),
        build_worker_argv(TARGET, running=True),
        build_worker_argv(TARGET, running=False),
        build_reindex_argv(TARGET, max_new_chunks=1, batch_limit=1),
        build_choice_argv(TARGET),
    ):
        assert "cd" not in argv
        assert "&&" not in argv
        touching = next(index for index, token in enumerate(argv) if TARGET.directory in token)
        assert argv.index("sudo") < touching
        assert argv[touching].startswith("/")


def test_a_path_that_is_already_absolute_is_not_joined_again():
    """배선이 기계에 맞춰 절대 경로를 넘기는 날 경로가 두 번 이어 붙으면, 그 명령은 없는 파일을
    가리키고 회차가 전부 실패한다."""
    target = ComposeTarget(
        directory="/srv/pilot",
        compose_file="/etc/taco/compose.yml",
        project_name="pilot",
        env_files=("/etc/taco/.env",),
        service="worker",
        profile="sync",
    )

    argv = build_index_argv(target, max_new_per_day=1)

    assert argv[argv.index("--env-file") + 1] == "/etc/taco/.env"
    assert argv[argv.index("-f") + 1] == "/etc/taco/compose.yml"


def test_the_container_is_removed_and_dependencies_are_not_started():
    """`--rm`이 빠지면 회차마다 컨테이너가 남아 기계의 디스크를 먹는다.

    `--no-deps`가 빠지면 이미 떠 있는 저장소와 API를 다시 만들려 한다 — 검색이 끊긴다.
    """
    argv = build_index_argv(TARGET, max_new_per_day=1)

    assert "--rm" in argv
    assert "--no-deps" in argv


def test_the_remote_command_names_the_machine_and_does_not_carry_a_key():
    """접속 자격을 이 저장소가 들고 있으면 **저장소가 비밀을 쥐게 된다.**"""
    command = build_remote_command(HOST, "echo hi")

    assert command[:3] == ["gcloud", "compute", "ssh"]
    assert "--project=proj" in command
    assert "--zone=zone-a" in command
    assert "vm-1" in command
    assert command[-1] == "--command=echo hi"
    assert not any("-i" == part or part.endswith(".pem") for part in command)


def test_the_full_command_goes_through_the_fence():
    """색인도 수집과 **같은 길**을 쓴다. 전에는 셸 문자열을 직접 만들어 보내 울타리를 지나지
    않았고, 그래서 금지 글자가 섞인 명령이 거절 없이 나갔다."""
    command = build_index_command(HOST, TARGET, max_new_per_day=3)

    assert command[:3] == ["gcloud", "compute", "ssh"]
    assert command[-1].startswith("--command=sudo docker compose ")
    assert "--max-new-per-day 3" in command[-1]


def test_an_empty_machine_name_runs_it_right_here():
    """기계 이름이 비면 이 기계에서 돈다 — 기계를 옮기는 결정이 설정 변경으로 끝난다."""
    command = build_index_command(
        RemoteHost(project="", zone="", name=""), TARGET, max_new_per_day=3
    )

    assert command[:3] == ["sudo", "docker", "compose"]


# ---------------------------------------------------------------------------
# 요약을 읽지 못한 것과 "변경이 없었다"는 **다른 것**이다
# ---------------------------------------------------------------------------
def test_a_summary_is_read_from_the_output():
    summary = parse_summary(_output(received=2, done=2, embedded=5))

    assert summary == _summary(received=2, done=2, embedded=5)


def test_the_last_summary_line_wins():
    """읽기 전용 원장 계정은 기동 때 권한 경고를 남긴다 — 첫 줄을 읽으면 그것을 요약으로 본다."""
    summary = _summary_line(received=1, done=1, embedded=1)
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
    stdout = _summary_line(received=1, done=1, reused=1) + "{깨진\n"

    assert parse_summary(CommandResult(exit_code=0, stdout=stdout))["reused"] == 1


def test_a_json_value_that_is_not_an_object_is_skipped():
    stdout = "[1, 2]\n" + _summary_line(done=1)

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
            stdout=_summary_line(done=2),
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


def test_a_round_that_indexed_nothing_is_a_failure():
    """한 건도 들어가지 못한 회차는 평소의 한두 건과 섞일 수 없다.

    한 건의 일시 실패로는 빨간불이 켜지지 않는다 — 그 경계와 근거는
    `tests/unit/test_index_failure_verdict.py`가 소유한다.
    """
    reason = index_failure_reason({**_summary(failed=2), "exit_code": 0})

    assert "2건" in reason
    assert "한 건도 들어가지 못했다" in reason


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


# ---------------------------------------------------------------------------
# 상시 워커 명령 — **되돌릴 때만 쓴다**
#
# 지금 이 명령을 보내는 배선은 없다(색인을 깨우는 자리가 수집 회차 DAG로 옮겨져 그 워커가
# 없다). 그 사실은 `tests/unit/test_variant_round_contract.py`가 DAG 쪽에서 고정하고, 여기서는
# **되돌릴 때 쓸 명령의 모양**을 고정한다 — 되돌리는 사람이 명령을 다시 짓지 않아도 되게.
# ---------------------------------------------------------------------------
def test_stopping_and_starting_the_worker_use_different_commands():
    """같은 명령이면 멈춤과 켜기가 구별되지 않고, 복구가 아무것도 하지 않는다."""
    stop = build_worker_argv(TARGET, running=False)
    start = build_worker_argv(TARGET, running=True)

    assert stop[-2:] == ["stop", TARGET.service]
    assert "up" in start and "-d" in start
    assert stop != start


def test_starting_the_worker_does_not_recreate_dependencies():
    """저장소와 API는 이미 떠 있다 — 함께 띄우려 하면 검색이 끊긴다."""
    assert "--no-deps" in build_worker_argv(TARGET, running=True)


def test_failing_to_restart_the_worker_says_what_it_costs():
    """켜지 못한 쪽이 더 나쁘다 — 꺼진 채로 두면 **색인이 조용히 멈춘다.**"""
    reason = worker_failure_reason(CommandResult(exit_code=1, stdout=""), running=True)

    assert "다시 켜지 못했다" in reason
    assert "조용히 멈춘다" in reason


def test_failing_to_stop_the_worker_says_why_it_matters():
    reason = worker_failure_reason(CommandResult(exit_code=1, stdout=""), running=False)

    assert "멈추지 못했다" in reason
    assert "거절당한다" in reason


def test_a_successful_worker_change_is_not_a_failure():
    for running in (True, False):
        assert worker_failure_reason(CommandResult(exit_code=0, stdout=""), running=running) == ""


def test_the_full_reindex_uses_the_same_service_with_a_different_entrypoint():
    """서비스를 따로 두면 환경파일과 메모리 상한이 두 곳에서 관리되고 한쪽만 고쳐진다."""
    argv = build_reindex_argv(TARGET, max_new_chunks=500, batch_limit=50)

    start = argv.index("run")
    assert argv[start : start + 4] == ["run", "--rm", "--no-deps", TARGET.service]
    assert argv[start + 4 : start + 4 + len(REINDEX_ENTRYPOINT)] == list(REINDEX_ENTRYPOINT)
    assert argv[argv.index(BATCH_FLAG) + 1] == "50"
    assert argv[argv.index(REINDEX_BUDGET_FLAG) + 1] == "500"


def test_the_full_reindex_entrypoint_asks_for_every_document():
    """증분과 같은 진입점을 쓰면 전수 색인이 바뀐 것만 색인한다 — 세대가 완성되지 않는다."""
    assert REINDEX_ENTRYPOINT == ("python", "scripts/index_ai_search.py", "--all")


def test_the_full_reindex_keeps_its_output_in_the_record():
    """한 번 돌리는 작업이라 **무엇이 나왔는지가 그 회차의 유일한 기록**이다."""
    outcome = reindex_all(
        HOST,
        TARGET,
        max_new_chunks=5,
        batch_limit=5,
        runner=lambda c: CommandResult(exit_code=0, stdout="색인 완료: 5483개", stderr=""),
    )
    record = outcome.as_record()

    assert record["exit_code"] == 0
    assert "5483" in str(record["output"])


def test_a_very_long_reindex_output_is_bounded():
    """작업 사이로 넘어가는 값이라 끝없이 키울 수 없다."""
    outcome = reindex_all(
        HOST,
        TARGET,
        max_new_chunks=5,
        batch_limit=5,
        runner=lambda c: CommandResult(exit_code=0, stdout="가" * 50000, stderr=""),
    )

    assert len(str(outcome.as_record()["output"])) <= MAX_RECORDED_OUTPUT


def test_a_failed_reindex_is_a_failure():
    record = reindex_all(
        HOST,
        TARGET,
        max_new_chunks=5,
        batch_limit=5,
        runner=lambda c: CommandResult(exit_code=2, stdout="", stderr="끊김"),
    ).as_record()

    assert "2" in reindex_failure_reason(record)


def test_a_clean_reindex_is_not_a_failure():
    record = reindex_all(
        HOST,
        TARGET,
        max_new_chunks=5,
        batch_limit=5,
        runner=lambda c: CommandResult(exit_code=0, stdout="", stderr=""),
    ).as_record()

    assert reindex_failure_reason(record) == ""


# ---------------------------------------------------------------------------
# 같은 세대를 두 프로세스가 동시에 쓰지 못한다 — **울타리가 실제로 있는가**
# ---------------------------------------------------------------------------
def test_both_index_entrypoints_take_the_same_lock():
    """키가 한 곳에만 있어야 울타리가 성립한다.

    전에는 증분 워커만 잠금을 잡고 전수 배치는 잡지 않았다. 운영 문서가 "사람이 워커를 멈추고
    돌린다"로 그 빈 곳을 메우고 있었고, DAG 주석은 "저장소 잠금이 거절한다"고 **사실이 아닌
    것을 적고 있었다.** 지금은 둘 다 저장소의 같은 자리를 쓴다.

    덮어쓰기가 왜 조용한가: 전수가 세대 행을 지우고 다시 넣으면 그 사이 증분이 써 넣은 공고가
    사라지고, 그 공고의 작업은 이미 완료로 마감돼 **다시 색인되지 않는다.**
    """
    root = CRAWLING_ROOT
    for relative in ("scripts/run_search_sync.py", "scripts/index_ai_search.py"):
        source = (root / relative).read_text(encoding="utf-8")
        assert "generation_lock()" in source, f"{relative}가 잠금을 잡지 않는다"
        # 키를 진입점에서 직접 만들면 한 글자가 달라진 순간 서로를 막지 못한다.
        assert "pg_try_advisory_lock" not in source, f"{relative}가 잠금 키를 직접 만든다"


def test_the_lock_key_lives_in_one_place():
    from src.infra.repositories.search_index_repository import SearchIndexRepository

    assert SearchIndexRepository.LOCK_PREFIX == "rag-sync:"


# ---------------------------------------------------------------------------
# 요약의 수치 이름이 **실제 진입점의 것과 같은가** —
# 그 계약은 회차를 한 번 실제로 돌려 보는 자리가 본다:
# tests/unit/test_search_sync.py 의 test_the_summary_carries_every_key_the_orchestrator_reads
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# 예산이 바닥난 회차가 **초록으로 끝나지 않는다**
# ---------------------------------------------------------------------------
def test_a_deferred_round_is_not_drained():
    """한도에 걸려 미뤄진 작업은 실패도 완료도 아니라 다른 수치가 모두 0이 된다.

    그것을 "비었다"로 읽으면 **큐가 그대로인데 회차가 초록으로 끝난다** — 경고도 없었다.
    """
    assert is_drained(_summary(deferred=1)) is False


def test_a_deferred_round_stops_repeating_but_says_it_is_not_empty():
    """더 돌려도 같은 한도에 걸린다 — 반복은 멈추되 비었다고 말하지 않는다."""
    outcome = drain_index(
        HOST,
        TARGET,
        max_new_per_day=5,
        max_passes=9,
        runner=lambda c: _output(deferred=3),
    )

    assert outcome.passes == 1
    assert outcome.exhausted is True
    assert "미뤄졌다" in pending_reason(outcome.as_record())


def test_a_deferred_round_is_a_warning_not_a_failure():
    """예산 소진은 고장이 아니다 — 빨간불로 두면 예산을 다 쓴 날마다 실패가 온다."""
    record = drain_index(
        HOST, TARGET, max_new_per_day=5, max_passes=2, runner=lambda c: _output(deferred=1)
    ).as_record()

    assert index_failure_reason(record) == ""


def test_the_warning_tells_the_two_cases_apart():
    """손 쓸 곳이 다르다 — 예산을 올리는 일과 회차 상한을 올리는 일."""
    budget = {**_summary(deferred=2), "exhausted": True, "passes": 1, "exit_code": 0}
    passes = {**_summary(done=5), "exhausted": True, "passes": 20, "exit_code": 0}

    assert "예산" in pending_reason(budget)
    assert "회차 상한" in pending_reason(passes)


# ---------------------------------------------------------------------------
# 이 회차가 쓸 조합·세대 — **비워 두고 눌러도 된다**
#
# 전에는 빈 값을 거절했다. 그 판단의 근거(빈 덮어쓰기가 그 기계의 설정을 가려 코드 기본값의
# 세대를 만든 회차가 초록으로 끝난다)는 지금도 맞지만, 평범한 쓰임은 "지금 돌고 있는 그대로 다시
# 만든다"다 — 그때 사람이 이름을 외워 적게 하면 틀린 이름을 적은 회차가 엉뚱한 세대를 만든다.
# 그래서 거절 대신 **그 기계가 지금 쓰는 값으로 채운다.** 거절은 채우지 못했을 때만 남는다.
# ---------------------------------------------------------------------------
def _choice_output(variant: str, generation: str, *, noise: str = "") -> CommandResult:
    """그 기계가 내놓는 모양. 앞에 다른 줄이 섞여도 **마지막 JSON 줄**을 읽어야 한다."""
    body = json.dumps({"variant": variant, "generation": generation})
    return CommandResult(exit_code=0, stdout=f"{noise}\n{body}\n" if noise else f"{body}\n")


def test_the_round_fills_an_empty_choice_from_the_machine():
    """① 회차 설정이 비면 **그 기계가 지금 쓰는 값**으로 채운다."""
    chosen = round_choice(
        HOST,
        TARGET,
        variant="",
        generation="",
        runner=lambda command: _choice_output("baseline", "rag-v3"),
    )

    assert chosen == {"variant": "baseline", "generation": "rag-v3"}


def test_the_round_setting_wins_over_the_machine():
    """② 설정에 값이 있으면 그 값이 이긴다 — 다른 조합을 시험하는 길이 그쪽이다."""
    chosen = round_choice(
        HOST,
        TARGET,
        variant="context-chunking",
        generation="ctx-v1",
        runner=lambda command: pytest.fail("설정에 값이 있으면 그 기계를 읽지 않는다"),
    )

    assert chosen == {"variant": "context-chunking", "generation": "ctx-v1"}


def test_a_machine_that_cannot_be_read_refuses_the_round():
    """③ 읽지 못하면 **거절한다.** 넘어가면 빈 덮어쓰기가 나가 처음 문제로 돌아간다."""
    with pytest.raises(RoundChoiceUnresolved) as refused:
        round_choice(
            HOST,
            TARGET,
            variant="",
            generation="",
            runner=lambda command: CommandResult(exit_code=1, stdout="", stderr="no such service"),
        )

    assert "no such service" in str(refused.value), "왜 못 읽었는지가 사유에 없다"


def test_output_without_a_json_line_refuses_the_round():
    """사람이 읽는 글만 돌아오면 그것을 값으로 읽지 않는다 — 읽으면 조합 이름이 아닌 것이 간다."""
    with pytest.raises(RoundChoiceUnresolved):
        round_choice(
            HOST,
            TARGET,
            variant="",
            generation="",
            runner=lambda command: CommandResult(exit_code=0, stdout="설정을 읽었습니다\n"),
        )


def test_an_empty_machine_variant_resolves_to_the_declared_default():
    """④ 그 기계의 조합이 비어 읽히면 **선언 기본 조합 이름**으로 채운다.

    빈 값의 뜻은 "선언 기본 조합"이고 그 이름은 저장소가 안다. 그대로 넘기면 덮어쓰기가 비고,
    회차 로그에도 무엇으로 돌았는지가 남지 않는다.
    """
    chosen = round_choice(
        HOST,
        TARGET,
        variant="",
        generation="",
        runner=lambda command: _choice_output("", "rag-v3"),
    )

    assert chosen == {"variant": declared_default_variant(), "generation": "rag-v3"}


def test_a_generation_the_repository_cannot_guess_refuses_the_round():
    """세대는 기계에 매달린 값이라 저장소가 모른다 — 읽히지 않으면 채울 값이 없다."""
    with pytest.raises(RoundChoiceUnresolved) as refused:
        resolve_round_choice("", "", {"variant": "baseline", "generation": ""}, "baseline")

    assert "generation" in str(refused.value)


def test_the_values_that_go_into_the_override_are_never_empty():
    """⑤ **불변식**: 덮어쓰기로 넘어가는 두 값은 결코 비지 않는다.

    이 불변식이 깨지는 모습은 조용하다 — 빈 덮어쓰기가 그 기계의 설정을 가리고, 가려진 자리에서
    배치가 코드 기본값의 세대를 만들며 회차는 초록으로 끝난다.
    """
    for variant, generation, machine in (
        ("", "", {"variant": "baseline", "generation": "rag-v3"}),
        ("  ", "  ", {"variant": " baseline ", "generation": " rag-v3 "}),
        ("ctx", "", {"variant": "", "generation": "rag-v3"}),
        ("", "ctx-v1", {"variant": "", "generation": ""}),
    ):
        chosen = resolve_round_choice(variant, generation, machine, "baseline")

        assert all(chosen.values()), chosen
        argv = build_reindex_argv(
            TARGET,
            max_new_chunks=1,
            batch_limit=1,
            variant=chosen["variant"],
            generation=chosen["generation"],
        )
        assert f"SEARCH_VARIANT={chosen['variant']}" in argv
        assert f"SEARCH_INDEX_GENERATION={chosen['generation']}" in argv
        assert "SEARCH_VARIANT=" not in argv, "빈 덮어쓰기가 명령에 들어갔다"
        assert "SEARCH_INDEX_GENERATION=" not in argv


def test_reading_the_choice_runs_the_entrypoint_in_the_same_bundle():
    """다른 자리에서 읽으면 거기 설정이 달라도 아무것도 실패하지 않고, 회차는 그 값을 믿는다."""
    argv = build_choice_argv(TARGET)

    assert argv[-len(CHOICE_ENTRYPOINT) :] == list(CHOICE_ENTRYPOINT)
    assert TARGET.service in argv
    assert "--rm" in argv and "--no-deps" in argv


@pytest.mark.parametrize("code", [401, 402, 403])
@pytest.mark.parametrize("done", [0, 3])
def test_account_refusal_is_not_daily_budget_exhaustion(code, done):
    record = _summary(done=done, deferred=1, failed=1)
    record[FAILURE_KEY] = [{"kind": f"AIProviderError:{code}", "stage": "embedding", "count": 1}]
    assert str(code) in index_failure_reason(record)
    assert not pending_reason(record)
    assert not index_advisories(record)


def test_keep_processing_cached_jobs_until_no_progress_or_account_error():
    for final in (_output(deferred=1), _output(done=2, failed=1, deferred=1), _output()):
        results = iter([_output(done=80, deferred=20), final])
        outcome = drain_index(
            HOST, TARGET, max_new_per_day=500, max_passes=20, runner=lambda _, it=results: next(it)
        )
        assert outcome.passes == 2 and outcome.exhausted
        assert outcome.summary["done"] >= 80


def test_coverage_threshold_and_final_snapshot():
    from scripts.orchestration.indexing import _add, coverage_report

    record = _summary()
    for indexed in (94, 95, 96):
        _add(record, parse_summary(_output(vector_total=100, vector_indexed=indexed)))
        assert bool(coverage_report(record)) == (indexed < 95)
    assert not coverage_report({})
    assert not coverage_report({"vector_total": 0, "vector_indexed": 0})
