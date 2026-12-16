"""
고리를 부르는 자리 — 명령을 만들고, 결과를 읽고, 무엇을 알릴지 정한다.

이 자리에서 조용히 지나갈 수 있는 것은 **회차가 죽은 것**이다. 판정을 내놓지 않은 출력을 빈
결과로 읽으면 "처리할 이벤트가 없었다"와 같은 모양이 되고, 둘은 사람이 해야 하는 일이 다르다.
"""

from __future__ import annotations

import ast
import dataclasses
import json

import pytest

from dags._config import REPO_ROOT, RepairConfig
from scripts.orchestration import auto_repair as loop
from scripts.orchestration import repair_report
from scripts.orchestration.remote import fence
from tests.repair import launch_at as _launch


class TestReadingTheRoundResult:
    def test_a_verdict_is_read_from_the_last_json_line(self):
        result = loop.read_result(True, "로그 한 줄\n" + json.dumps({"action": "ready"}))
        assert result.action == "ready"

    def test_an_output_with_no_verdict_is_a_crash_not_a_blank(self):
        """빈 결과로 이어가면 모형이 돌다 죽은 것과 이벤트가 없던 것이 같은 모양으로 남는다."""
        assert loop.read_result(False, "Traceback...").action == "crashed"

    def test_broken_json_is_a_crash_too(self):
        assert loop.read_result(True, "{깨진 줄").action == "crashed"

    def test_the_report_of_a_crashed_round_carries_its_output(self):
        """원인은 컨테이너의 출력에만 있다. 빠지면 사람이 서버에서 같은 명령을 다시 실행해야 한다."""
        crashed = loop.read_result(False, "RuntimeError: the real cause")
        step = loop._stopped({"code": "X"}, "멈췄다", crashed)
        assert "the real cause" in step.message and step.level == "failure"

    def test_several_reasons_come_back_as_lines(self):
        result = loop.read_result(
            True, json.dumps({"action": "blocked", "reasons": ["하나", "둘"]})
        )
        assert result.reason.splitlines() == ["하나", "둘"]


class TestTheCommandItBuilds:
    def test_the_entrypoint_exists_in_the_repository(self):
        """옮겨지는 날 한쪽만 고쳐지면 DAG가 없는 파일을 부르고, 그 실패는 '조용히 돌지 않는
        것'으로 보인다."""
        assert (REPO_ROOT / loop.ENTRYPOINT).is_file()

    def test_the_event_goes_in_a_file_not_on_the_command_line(self, tmp_path):
        """이벤트에는 역추적이 들어 있어 길다. 길이 상한에 걸리면 잘린 이벤트로 회차가 돈다."""
        written: list[list[str]] = []

        def run(command):
            written.append([str(part) for part in command])
            return True, ""

        path = loop.put_file(run, str(tmp_path / "in.json"), {"code": "A"})
        assert path == str(tmp_path / "in.json")
        # 입력은 **일이 도는 기계에** 적혀야 한다. 오케스트레이터에 적으면 원격 회차가 읽지 못한다.
        assert written[0][:2] == ["mkdir", "-p"]
        assert written[1][0].startswith("python")
        import base64

        assert json.loads(base64.b64decode(written[1][-1]))["code"] == "A"

    def test_the_input_survives_characters_the_remote_fence_refuses(self, tmp_path):
        """오류 본문에는 어떤 글자든 온다 — 울타리가 거절하는 글자가 회차를 죽이면 안 된다."""
        sent: list[list[str]] = []

        def run(command):
            sent.append([str(part) for part in command])
            return True, ""

        loop.put_file(run, str(tmp_path / "in.json"), {"details": "a && b ; c > d | e $(f)"})
        for command in sent:
            fence(command)


class TestWhatWakesTheLoop:
    def test_no_event_means_an_idle_round(self, tmp_path):
        step = loop.next_event(_launch(tmp_path))
        assert step.state == {"idle": True}
        assert step.title == "", "할 일이 없는 회차가 알림을 보내면 알림이 뜻을 잃는다"

    def test_the_remaining_events_are_counted_not_dropped(self, tmp_path):
        from scripts.orchestration import repair_events

        launch = _launch(tmp_path)
        for code in ("A", "B", "C"):
            repair_events.publish({"code": code}, __import__("pathlib").Path(launch.event_ledger))
        step = loop.next_event(launch)
        assert step.state["event"]["code"] == "A"
        assert step.state["waiting"] == 2
        # 센다는 말로는 부족하다 — 실제로 다음 회차가 집는지 본다. 세기만 하고 표식을 끝까지
        # 옮기면 나머지는 영구히 사라진다.
        assert loop.next_event(launch).state["event"]["code"] == "B"
        assert loop.next_event(launch).state["event"]["code"] == "C"
        assert loop.next_event(launch).state == {"idle": True}


class TestWhatGetsAnnounced:
    def test_an_idle_round_announces_nothing(self, tmp_path):
        sent: list[str] = []
        state = loop.announce(None, None, loop.Step({"idle": True}))
        assert state == {"idle": True}
        assert sent == []

    def test_a_refusal_is_announced_without_failing(self, tmp_path, monkeypatch):
        """손대지 않기로 한 것은 고장이 아니다 — 빨간불로 바꾸면 빨간불이 뜻을 잃는다."""
        from scripts.orchestration import notifications

        sent: list[tuple[str, object]] = []
        monkeypatch.setattr(
            notifications,
            "notify",
            lambda target, title, lines, severity=None, **k: sent.append((title, severity)),
        )
        monkeypatch.setattr(
            notifications,
            "fail_with_alert",
            lambda *a, **k: (_ for _ in ()).throw(AssertionError("거절로 실패시켰다")),
        )
        loop.announce(None, None, loop.Step({"idle": True}, "손대지 않는다", "거절이다", "success"))
        assert sent and sent[0][1] is notifications.Severity.SUCCESS

    def test_an_escalation_fails_the_task(self, monkeypatch):
        from scripts.orchestration import notifications

        raised: list[str] = []
        monkeypatch.setattr(
            notifications,
            "fail_with_alert",
            lambda target, title, reason, logger, **k: raised.append(title),
        )
        monkeypatch.setattr(notifications, "notify", lambda *a, **k: None)
        loop.announce(
            None, None, loop.Step({}, "사람을 부른다", "되돌린 자리도 성하지 않다", "failure")
        )
        assert raised == ["사람을 부른다"]


class TestTheContainerItStarts:
    def _command(self, tmp_path) -> list[str]:
        return loop.in_container(_launch(tmp_path), ["python", loop.ENTRYPOINT, "settle"])

    def test_the_remote_host_accepts_every_character(self, tmp_path):
        """원격으로 보내는 명령의 검사를 통과하지 못하면 회차가 시작 전에 예외로 끝난다."""
        fence(self._command(tmp_path))

    def test_it_runs_the_image_as_the_owner_of_the_workspace(self, tmp_path):
        command = self._command(tmp_path)
        assert command[command.index("--user") + 1] == "1000:1000"
        assert f"/opt/taco/repair-workspace:{loop.WORKSPACE_INSIDE}" in command
        # 이미지 이름 뒤는 `timeout`의 인자다 — 제한 시간, 그다음이 실행할 명령이다.
        image = command.index("taco-repair-loop")
        assert command[image - 1] == "timeout"
        assert command[image + 1 :] == ["3300", "python", loop.ENTRYPOINT, "settle"]

    def test_credentials_come_from_the_file_only(self, tmp_path):
        command = self._command(tmp_path)
        assert command[command.index("--env-file") + 1] == "/opt/taco/repair.env"
        assert not any(part.startswith(("GH_TOKEN", "CLAUDE_CODE")) for part in command)

    def test_git_asks_gh_for_the_token(self, tmp_path):
        command = self._command(tmp_path)
        assert f"GIT_CONFIG_COUNT={len(loop.GIT_SETTINGS)}" in command
        assert "GIT_CONFIG_VALUE_0=!gh auth git-credential" in command

    def test_the_api_on_the_same_machine_is_protected(self, tmp_path):
        command = self._command(tmp_path)
        assert "--memory=900m" in command and "--oom-score-adj=500" in command


class TestTheWiringPassesEverything:
    """DAG가 `Launch`의 필드를 빠뜨리면 고리는 이미지 밖에서 실행돼 시작하지 못한다."""

    @staticmethod
    def _launch_call() -> ast.Call:
        source = (REPO_ROOT / "dags" / "auto_repair.py").read_text(encoding="utf-8")
        calls = [
            node
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "Launch"
        ]
        assert len(calls) == 1
        return calls[0]

    def test_the_dag_passes_every_field(self):
        call = self._launch_call()
        assert not call.args, "이름 없이 넘기면 어느 필드를 넘겼는지 확인할 수 없다"
        passed = {keyword.arg for keyword in call.keywords}
        assert passed == {field.name for field in dataclasses.fields(loop.Launch)}

    def test_no_field_has_a_default(self):
        """기본값이 있으면 배선이 빠뜨려도 DAG가 그대로 올라간다."""
        for field in dataclasses.fields(loop.Launch):
            assert field.default is dataclasses.MISSING, field.name

    def test_every_value_the_dag_reads_exists(self):
        known = {field.name for field in dataclasses.fields(RepairConfig)}
        read = {
            node.attr
            for node in ast.walk(self._launch_call())
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "CONFIG"
        }
        assert read <= known


class TestTheReportForAHuman:
    EVENT = {"dag": "collect", "task": "run", "code": "X", "http_status": 402, "message": "거절"}

    @pytest.mark.parametrize("stopped_by", sorted(repair_report._GUIDES))
    def test_it_always_has_the_five_items(self, stopped_by):
        report = repair_report.diagnose(self.EVENT, stopped_by, ["근거 한 줄"])
        for item in ("증상", "확인한 것과 근거", "모르는 것", "시도한 것", "다음 행동"):
            assert f"**{item}**" in report
        assert "- 근거 한 줄" in report and "collect.run" in report

    def test_an_environment_failure_names_what_to_check(self):
        assert "결제" in repair_report.diagnose(self.EVENT, "environment", ["사유"])
