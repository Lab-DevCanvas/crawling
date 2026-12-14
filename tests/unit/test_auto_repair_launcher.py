"""
고리를 부르는 자리 — 명령을 만들고, 결과를 읽고, 무엇을 알릴지 정한다.

이 자리에서 조용히 지나갈 수 있는 것은 **회차가 죽은 것**이다. 판정을 내놓지 않은 출력을 빈
결과로 읽으면 "처리할 이벤트가 없었다"와 같은 모양이 되고, 둘은 사람이 해야 하는 일이 다르다.
"""

from __future__ import annotations

import json

from dags._config import REPO_ROOT
from scripts.orchestration import auto_repair as loop


def _launch(tmp_path) -> loop.Launch:
    return loop.Launch(
        workspace=str(tmp_path),
        event_ledger=str(tmp_path / "events.jsonl"),
        event_marker=str(tmp_path / "events.read"),
        big_model="big",
        small_model="small",
        model_timeout=60,
        image="taco-crawling",
        container="taco-api",
        round_input=str(tmp_path / "in.json"),
        settle_input=str(tmp_path / "settle.json"),
    )


class TestReadingTheRoundResult:
    def test_a_verdict_is_read_from_the_last_json_line(self):
        result = loop.read_result(True, "로그 한 줄\n" + json.dumps({"action": "ready"}))
        assert result.action == "ready"

    def test_an_output_with_no_verdict_is_a_crash_not_a_blank(self):
        """빈 결과로 이어가면 모형이 돌다 죽은 것과 이벤트가 없던 것이 같은 모양으로 남는다."""
        assert loop.read_result(False, "Traceback...").action == "crashed"

    def test_broken_json_is_a_crash_too(self):
        assert loop.read_result(True, "{깨진 줄").action == "crashed"

    def test_several_reasons_come_back_as_lines(self):
        result = loop.read_result(
            True, json.dumps({"action": "blocked", "reasons": ["하나", "둘"]})
        )
        assert result.reason.splitlines() == ["하나", "둘"]


class TestTheCommandItBuilds:
    def test_the_entrypoint_exists_in_the_repository(self):
        """옮겨지는 날 한쪽만 고쳐지면 DAG가 없는 파일을 부르고, 그 실패는 '조용히 돌지 않는
        것'으로 보인다."""
        from dags._config import REPO_ROOT

        assert (REPO_ROOT / loop.ENTRYPOINT).is_file()

    def test_the_models_are_passed_through(self, tmp_path):
        command = loop.round_command(
            "round",
            input_path="in.json",
            workspace=str(tmp_path),
            big_model="big",
            small_model="small",
        )
        assert "--big-model" in command and "big" in command

    def test_the_settle_stage_needs_no_model(self, tmp_path):
        command = loop.round_command("settle", input_path="s.json", workspace=str(tmp_path))
        assert "--big-model" not in command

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
        from scripts.orchestration.remote import fence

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


class TestWhereEachCommandRuns:
    """회차와 배포는 **다른 자리에서** 돌아야 한다.

    회차가 쓰는 넷(저장소 의존성·pytest·git·gh)이 어느 기계에도 다 있지 않아 이미지를 뒀고,
    배포와 되돌리기는 gcloud·docker가 있는 호스트에서 돈다. 한 자리로 몰면 어느 한쪽이 반드시
    자기 도구 없는 자리에서 돈다.
    """

    def _launch(self, **extra):
        return loop.Launch(
            workspace="/opt/taco/repair-workspace",
            event_ledger="/state/e.jsonl",
            event_marker="/state/e.read",
            big_model="big",
            small_model="small",
            model_timeout=60,
            image="taco-infocroll-api",
            container="taco-api",
            round_input="/io/round-input.json",
            settle_input="/io/settle-input.json",
            io_dir="/io",
            **extra,
        )

    def test_the_round_runs_inside_the_image_with_the_workspace_mounted(self):
        command = loop.in_container(
            self._launch(loop_image="taco-repair-loop", run_as="1000:1000"),
            ["python", "-X", "utf8", loop.ENTRYPOINT, "round"],
        )
        assert "taco-repair-loop" in command
        assert f"/opt/taco/repair-workspace:{loop.WORKSPACE_INSIDE}" in command
        # 진입점이 명령의 첫 칸과 겹치면 `python python ...`이 된다 — 이미지 뒤에 해석기
        # 이름이 다시 오지 않아야 한다.
        assert command[command.index("taco-repair-loop") + 1] != "python"
        assert command[command.index("--entrypoint") + 1] == "python"
        # 사용자를 주지 않으면 git이 걸어 준 복사본을 "dubious ownership"으로 거절한다.
        assert command[command.index("--user") + 1] == "1000:1000"

    def test_without_an_image_the_round_runs_where_the_workspace_is(self):
        """이미지를 비우는 선택이 남아 있어야 한다 — 해석기 판이 맞는 기계라면 그대로 돈다."""
        launch = self._launch(loop_image="")
        assert loop._inside(launch, "/io/round-input.json") == "/io/round-input.json"
        assert loop._inside_workspace(launch) == launch.workspace

    def test_with_an_image_the_paths_point_inside_it(self):
        launch = self._launch(loop_image="taco-repair-loop")
        assert loop._inside(launch, "/io/round-input.json") == f"{loop.IO_INSIDE}/round-input.json"
        assert loop._inside_workspace(launch) == loop.WORKSPACE_INSIDE


class TestWhatTheDeployNeedsBeyondTools:
    """배포 자리에 **도구만** 있어서는 모자란다.

    배포 스크립트는 없으면 멈추겠다고 선언한 환경값이 있고, 고리의 ssh 세션에는 사람의 셸
    환경이 없다. 그 값이 비면 배포는 넷째 줄에서 끝나고, 그 실패는 고치려던 자리와 무관한
    결말(재시도·되돌리기)로 흘러간다 — 환경 문제가 판정 문제로 둔갑하는 그 모양이다.
    """

    def test_the_guarded_names_come_from_the_deploy_script_itself(self):
        """목록을 두 벌로 적으면 한쪽만 늘어나고, 늘어난 쪽이 조용히 이긴다."""
        script = (REPO_ROOT / "scripts" / "gcp_deploy.sh").read_text(encoding="utf-8")

        def run(command):
            assert command[0] == "cat"
            return True, script

        names = loop._guarded_keys(run, ".")
        assert names, "배포가 선언한 필수 환경값을 하나도 읽지 못했다"
        for name in names:
            assert f'"${{{name}}}' not in script or f"{name}:?" in script

    def test_a_missing_guarded_value_stops_before_the_deploy_runs(self):
        asked: list[list[str]] = []

        def run(command):
            asked.append([str(part) for part in command])
            if command[0] == "cat":
                return True, ': "${MONGODB_URI:?운영 담당자에게 받은 접속 문자열}"\n'
            if command[0] == "sh" and "test -n" in command[-1]:
                return False, ""
            return True, ""

        problem = loop._deployment_problem(run, "/opt/taco/repair-workspace")
        assert problem is not None
        assert "MONGODB_URI" in problem
