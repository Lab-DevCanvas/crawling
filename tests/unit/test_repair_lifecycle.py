"""자동 복구의 재시도 한도·배포 전제·검증 실패와 복구를 임시 원장으로 확인한다."""

import json
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts.orchestration import auto_repair as loop
from scripts.orchestration import repair_events


@pytest.fixture
def launch(tmp_path):
    return loop.Launch(
        str(tmp_path),
        str(tmp_path / "events"),
        str(tmp_path / "read"),
        "big",
        "small",
        30,
        "api",
        "web",
        str(tmp_path / "input"),
        str(tmp_path / "settle"),
        attempt_file=str(tmp_path / "attempt"),
        accepted_file=str(tmp_path / "accepted"),
        republish_file=str(tmp_path / "sent"),
        io_dir=str(tmp_path),
    )


@pytest.fixture
def state():
    return {
        "event": {"code": "timeout", "source": "jobkorea"},
        "fingerprint": "timeout",
        "commit": "abc",
        "trace_id": "trace",
    }


def fake_host(monkeypatch, launch, *, head="abc", healthy=True, missing=""):
    def respond(cmd):
        if cmd[0] == "git":
            return True, head
        if cmd[0] == "cat":
            return True, ': "${DEPLOY_KEY:?missing}"'
        if cmd[0] == "bash":
            return healthy, "deploy log"
        if cmd[0] == "sh":
            return not (missing and missing in cmd[-1]), ""
        if cmd[0] in ("python3", "mkdir"):
            return loop.shell_runner(launch.workspace)(cmd)
        return True, ""

    host = Mock(side_effect=respond)
    monkeypatch.setattr(loop, "runner_for", lambda _: host)
    return host


@pytest.mark.parametrize(
    ("action", "level"),
    [
        ("refused", "success"),
        ("suite_dirty", "failure"),
        ("crashed", "failure"),
        ("deferred", "warning"),
        ("integrated", "success"),
    ],
)
def test_attempt_keeps_trace_and_only_deploys_integrated(monkeypatch, launch, state, action, level):
    fake_host(monkeypatch, launch)
    monkeypatch.setattr(
        loop,
        "round_runner",
        lambda _: (
            lambda cmd: (True, json.dumps({"action": action, "commit": "abc", "reason": "reason"}))
        ),
    )
    step = loop.attempt_round(launch, state, "trace")
    assert step.level == level
    assert step.state["idle"] is (action != "integrated")
    assert json.loads(Path(launch.round_input).read_text(encoding="utf-8"))["trace_id"] == "trace"
    if action == "integrated":
        assert step.state["commit"] == "abc"


def test_missing_mount_prevents_start(monkeypatch, launch, state):
    fake_host(monkeypatch, launch)
    image = replace(launch, loop_image="loop")
    step = loop.attempt_round(image, state, "t")
    assert step.state["action"] == "cannot_start"
    assert "REPAIR_ENV_FILE" in step.message
    image = replace(image, env_file="/env", gh_config="/gh")
    assert "REPAIR_GH_CONFIG" in loop._launch_problem(image, lambda cmd: (cmd[-1] != "/gh", ""))
    assert loop._launch_problem(image, lambda cmd: (True, "")) is None
    assert loop._inside(image, image.round_input) == "/io/input"
    with pytest.raises(ValueError):
        loop._inside(image, "/outside/input")
    assert loop._inside_workspace(image) == "/workspace"
    assert "/gh:/tmp/.config/gh:ro" in loop._verify_argv(image)


@pytest.mark.parametrize(
    ("head", "missing"), [("other", ""), ("abc", "docker"), ("abc", "DEPLOY_KEY")]
)
def test_deploy_stops_before_shell_when_preconditions_fail(
    monkeypatch, launch, state, head, missing
):
    host = fake_host(monkeypatch, launch, head=head, missing=missing)
    step = loop.deploy_and_verify(launch, state)
    assert step.level == "failure" and step.state["idle"]
    assert all(c.args[0][0] != "bash" for c in host.call_args_list)


@pytest.mark.parametrize(("healthy", "verified"), [(False, None), (True, False), (True, True)])
def test_deploy_records_verification_separately(monkeypatch, launch, state, healthy, verified):
    fake_host(monkeypatch, launch, healthy=healthy)
    verify = Mock(return_value=(verified, "verification log"))
    monkeypatch.setattr(loop, "round_runner", lambda _: verify)
    step = loop.deploy_and_verify(launch, state)
    assert step.state["verified"] is verified
    assert step.state["healthy"] is healthy
    assert verify.call_count == int(healthy)


def test_settle_retries_then_accepts_and_clears_only_this_failure(monkeypatch, launch, state):
    fake_host(monkeypatch, launch)
    answers = iter(["retry", "stop"])
    monkeypatch.setattr(
        loop, "round_runner", lambda _: lambda cmd: (True, json.dumps({"action": next(answers)}))
    )
    loop._bump_attempt(launch.attempt_file, "other")
    assert loop.settle(launch, state).state["action"] == "retry"
    assert loop.next_event(launch).state["event"]["code"] == "timeout"
    assert loop.next_event(launch).state["idle"]
    assert loop.settle(launch, state).state["attempts"] == 2
    assert loop._last_accepted(launch.accepted_file) == "abc"
    assert loop._counts(launch.attempt_file) == {"other": 1}
    assert json.loads(Path(launch.settle_input).read_text(encoding="utf-8"))["trace_id"] == "trace"


def test_rollback_stops_on_first_failure_and_reports_it(monkeypatch, launch, state):
    host = fake_host(monkeypatch, launch)
    host.side_effect = lambda cmd: (False, "failed")
    ask = Mock(
        side_effect=[
            loop.Result("rollback", {"rollback_commands": [["first"], ["second"]]}, ""),
            loop.Result("escalate", {}, ""),
        ]
    )
    monkeypatch.setattr(loop, "_ask_settle", ask)
    assert loop.settle(launch, state).level == "failure"
    host.assert_called_once_with(["first"])
    assert ask.call_args.args[2]["rollback_verified"] is False


def test_retry_limit_is_persistent(monkeypatch, launch, state):
    fake_host(monkeypatch, launch)
    monkeypatch.setattr(loop, "_ask_settle", lambda *_: loop.Result("retry", {}, ""))
    for _ in range(loop.MAX_REPUBLISH):
        assert loop.settle(launch, state).level == "warning"
    assert loop.settle(launch, state).state["action"] == "escalate"
    assert "상한" in loop._why_not_again(launch, state)
    assert (
        len(repair_events.unread(Path(launch.event_ledger), Path(launch.event_marker)))
        == loop.MAX_REPUBLISH
    )


def test_unwritable_counters_escalate(monkeypatch, launch, state):
    fake_host(monkeypatch, launch)
    broken = replace(launch, attempt_file=launch.workspace, republish_file=launch.workspace)
    assert loop.settle(broken, state).state["action"] == "escalate"
    assert not loop._republish(broken, state)
    assert "권한" in loop._why_not_again(broken, state)


def test_local_transport_preserves_unicode_and_reports_write_errors(launch):
    run = loop.runner_for(launch)
    loop.put_file(run, launch.round_input, {"message": "공고 오류"})
    assert json.loads(Path(launch.round_input).read_text(encoding="utf-8")) == {
        "message": "공고 오류"
    }
    with pytest.raises(RuntimeError):
        loop.put_file(lambda cmd: (False, "failed"), "input", {})
    assert loop.run_round(loop.round_runner(launch), ["false"]).action == "crashed"
