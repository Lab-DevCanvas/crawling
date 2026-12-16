"""고리의 한 회차와 그 뒤 — 병합 기록, 결과 확인, 재시도, 되돌리기를 임시 파일로 확인한다.

수집 서버에서 실행되는 명령만 대역으로 바꾼다. 실제 기계에도 GitHub에도 접속하지 않는다.
"""

from __future__ import annotations

import base64
import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from scripts.orchestration import auto_repair as loop
from scripts.orchestration import repair_events
from tests.repair import launch_at

EVENT = {"code": "TIMEOUT", "dag": "collect", "task": "run", "source": "saramin"}


class Host:
    """수집 서버의 대역. 고리 컨테이너가 돌려줄 답을 순서대로 낸다."""

    def __init__(self, *answers: dict[str, object] | str) -> None:
        self.answers = list(answers)
        self.stages: list[str] = []
        self.inputs: list[dict[str, object]] = []
        self.missing = ""

    def __call__(self, command):
        command = [str(part) for part in command]
        if command[0] == "python3":
            self.inputs.append(json.loads(base64.b64decode(command[-1])))
            return True, ""
        if command[:3] == ["sudo", "docker", "run"]:
            self.stages.append(command[command.index(loop.ENTRYPOINT) + 1])
            answer = self.answers.pop(0)
            return True, answer if isinstance(answer, str) else json.dumps(answer)
        return not (self.missing and self.missing in command), ""


@pytest.fixture
def launch(tmp_path):
    return launch_at(tmp_path)


@pytest.fixture
def connect(monkeypatch):
    def to(host: Host) -> Host:
        monkeypatch.setattr(loop, "runner_for", lambda _launch: host)
        return host

    return to


def _merged(commit: str = "a" * 40) -> dict[str, object]:
    return {"action": "integrated", "commit": commit, "pull_request": "https://example/pr/1"}


def _state() -> dict[str, object]:
    return {"event": EVENT, "fingerprint": repair_events.fingerprint(EVENT)}


def _pending(launch) -> dict[str, object]:
    """앞 회차가 병합한 상태를 만든다."""
    return loop.next_event(launch).state


@pytest.mark.parametrize(
    ("answer", "level"),
    [
        ({"action": "refused", "reason": "거절", "verdict": "refusal"}, "success"),
        ({"action": "refused", "reason": "한도", "verdict": "environment"}, "warning"),
        ({"action": "suite_dirty", "reason": "빨갛다"}, "failure"),
        ({"action": "not_integrated", "reason": "CI 실패"}, "failure"),
        ("Traceback ...", "failure"),
    ],
)
def test_a_round_that_did_not_merge_reports_and_leaves_nothing_pending(
    launch, connect, answer, level
):
    connect(Host(answer))
    step = loop.attempt_round(launch, _state(), "trace")

    assert step.level == level
    assert "**다음 행동**" in step.message
    assert not Path(launch.delivery_file).exists()


def test_a_merge_is_recorded_and_the_round_ends_without_waiting(launch, connect):
    """배포가 실행 중인 DAG 회차를 기다리므로, 병합한 회차가 배포를 기다리면 안 된다."""
    host = connect(Host(_merged()))
    step = loop.attempt_round(launch, _state(), "trace")

    assert step.level == "success" and step.state == {"idle": True}
    assert host.stages == ["round"]
    assert host.inputs[0]["trace_id"] == "trace"
    recorded = json.loads(Path(launch.delivery_file).read_text(encoding="utf-8"))
    assert recorded["commit"] == "a" * 40 and recorded["is_revert"] is False


def test_a_pending_merge_comes_before_new_events(launch, connect):
    connect(Host(_merged(), {"action": "pending"}))
    loop.attempt_round(launch, _state(), "trace")
    repair_events.publish({"code": "NEW"}, Path(launch.event_ledger))

    state = _pending(launch)
    assert "event" not in state
    # 결과가 아직 없으면 조용히 끝나고 기록이 남는다.
    step = loop.settle(launch, loop.attempt_round(launch, state, "t").state)
    assert step.title == "" and Path(launch.delivery_file).exists()


def test_a_verified_merge_clears_only_its_own_count(launch, connect):
    connect(Host(_merged(), {"action": "stop", "reason": "통과"}))
    loop._write_json(launch.attempt_file, {"other": ["b"]})
    loop.attempt_round(launch, _state(), "trace")
    step = loop.settle(launch, _pending(launch))

    assert step.level == "success"
    assert loop._read_json(launch.attempt_file) == {"other": ["b"]}
    assert loop.next_event(launch).state == {"idle": True}


def test_a_failed_verification_retries_then_reverts_every_merge(launch, connect):
    first, second, revert = "a" * 40, "b" * 40, "c" * 40
    host = connect(
        Host(
            _merged(first),
            {"action": "retry", "reason": "검증 실패"},
            _merged(second),
            {"action": "rollback", "reason": "상한"},
            {"action": "reverted", "commit": revert, "pull_request": "https://example/pr/3"},
            {"action": "reverted", "reason": "되돌린 상태는 통과"},
        )
    )
    loop.attempt_round(launch, _state(), "trace")
    assert loop.settle(launch, _pending(launch)).level == "warning"

    again = loop.next_event(launch).state
    assert again["event"]["code"] == "TIMEOUT"
    loop.attempt_round(launch, again, "trace")
    loop.settle(launch, _pending(launch))
    assert host.inputs[-2]["attempts"] == 2
    assert host.inputs[-1]["commits"] == [first, second]

    waiting = _pending(launch)
    assert waiting["delivery"]["commit"] == revert and waiting["delivery"]["is_revert"] is True
    step = loop.settle(launch, waiting)
    assert step.level == "warning" and "**다음 행동**" in step.message
    assert loop._read_json(launch.attempt_file) == {}


def test_a_revert_that_did_not_merge_calls_a_human(launch, connect):
    connect(
        Host(
            _merged(),
            {"action": "rollback", "reason": "상한"},
            {"action": "not_reverted", "reason": "충돌"},
        )
    )
    loop.attempt_round(launch, _state(), "trace")
    step = loop.settle(launch, _pending(launch))

    assert step.level == "failure" and "충돌" in step.message
    assert not Path(launch.delivery_file).exists(), "남으면 같은 실패가 회차마다 반복된다"


@pytest.mark.parametrize(
    ("missing", "knob"),
    [
        ("/opt/taco/repair.env", "REPAIR_ENV_FILE"),
        ("/opt/taco/repair-workspace/.git", "REPAIR_WORKSPACE"),
        ("taco-repair-loop", "REPAIR_LOOP_IMAGE"),
    ],
)
def test_a_missing_precondition_stops_before_the_container(launch, connect, missing, knob):
    host = connect(Host())
    host.missing = missing
    step = loop.attempt_round(launch, _state(), "trace")

    assert step.level == "failure" and knob in step.message
    assert host.stages == []


def test_a_quota_stop_wakes_the_same_event_up_to_the_limit(launch, connect):
    deferred = {"action": "deferred", "reason": "한도"}
    connect(Host(*[deferred] * (loop.MAX_REPUBLISH + 1)))
    state = _state()
    for _ in range(loop.MAX_REPUBLISH):
        assert loop.attempt_round(launch, state, "t").level == "warning"
        assert loop.next_event(launch).state["event"]["code"] == "TIMEOUT"
    last = loop.attempt_round(launch, state, "t")
    assert last.level == "failure" and "상한" in last.message
    assert loop.next_event(launch).state == {"idle": True}


def test_an_unwritable_record_is_reported(launch, connect, tmp_path):
    connect(Host(_merged()))
    step = loop.attempt_round(replace(launch, delivery_file=str(tmp_path)), _state(), "t")
    assert step.level == "failure" and "기록을 남기지 못해" in step.message


def test_the_input_file_keeps_its_characters(tmp_path):
    def run(command):
        # 원격 기계의 이름(`python3`)이 이 기계에 없을 수 있어 같은 해석기로 바꾼다.
        command = [sys.executable if part == "python3" else part for part in command]
        if command[0] == "mkdir":
            Path(command[-1]).mkdir(parents=True, exist_ok=True)
            return True, ""
        return loop._execute(command, 60)

    path = (tmp_path / "in" / "input.json").as_posix()
    loop.put_file(run, path, {"message": "공고 오류"})
    assert json.loads(Path(path).read_text(encoding="utf-8")) == {"message": "공고 오류"}
    with pytest.raises(RuntimeError):
        loop.put_file(lambda command: (False, "failed"), path, {})
