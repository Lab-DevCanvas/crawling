"""
고리 한 바퀴를 **모형 없이** 끝까지 돌려 본다.

이 파일이 필요한 이유: 울타리·시험 증거·분류는 각각 따로 시험되지만, 그것들이 **한 회차 안에서
순서대로 불리는지**는 따로 확인하지 않으면 아무도 모른다. 판정을 빠뜨린 집행부는 판정 하나하나가
초록인 채로 전부 통과시킨다.

그리고 네 번 돌리는 절차의 **순서**를 여기서 고정한다 — 시험을 먼저 올리고 코드를 나중에 올리지
않으면 "고치기 전에 빨갰다"는 관찰이 거짓이 된다.
"""

from __future__ import annotations

import json
import sys

import pytest

from scripts import repair_round
from scripts.repair_round import (
    ClaudeCli,
    ModelCall,
    ModelReply,
    ProposedChange,
    ScriptedModel,
    Signal,
    Workspace,
    observe_four_runs,
    one_round,
    pytest_result,
)
from src.core.services.repair import diagnose, testgen

_RATIONALE = "본문 선택자가 바뀐 사이트 구조에서 아무것도 찾지 못해 터진 자리를 고친다"

#: 이 시험이 쓰는 자리들. 실재하는 경로를 쓰는 이유가 둘이다 — 저장소에 없는 경로를 인용하는 것을
#: 검사기가 막고(`scripts/check_repo_paths.py`), 자리표시 기호(`<`, `>`)는 이 운영체제에서 파일
#: 이름이 되지 못한다. 이 시험은 임시 폴더에 실제로 파일을 만들므로 둘 다 피해야 한다.
_PARSER = "src/collectors/job/saramin/parser.py"
_OTHER = "src/core/services/collection/schema_mapping.py"
_NEW_TEST = "tests/unit/test_saramin_body.py"
_NEW_CODE = "src/collectors/job/saramin/client.py"


@pytest.fixture()
def workspace(tmp_path):
    target = tmp_path / _PARSER
    target.parent.mkdir(parents=True)
    target.write_text("def body(html):\n    return None\n", encoding="utf-8")
    return Workspace(root=tmp_path)


def _model(verdict: str, changes: list[dict[str, str]]) -> ScriptedModel:
    return ScriptedModel(
        replies=[
            ModelReply(
                json.dumps({"verdict": verdict, "why": "선택자가 맞지 않는다"}),
                input_tokens=900,
                output_tokens=120,
                model="claude-opus-5-5",
            ),
            ModelReply(
                json.dumps({"changes": changes}),
                input_tokens=1200,
                output_tokens=400,
                model="claude-haiku-5-5",
            ),
        ]
    )


def _signal(**overrides) -> Signal:
    defaults = dict(
        code="COLLECTION_ITEM_DETAIL",
        http_status=500,
        details={"kind": "permanent"},
        frames=(diagnose.Frame(_PARSER, 2, "body"),),
        trace_id="trace-1",
    )
    return Signal(**{**defaults, **overrides})


def _always_green(_command):
    return True, ""


def _red_until_fixed(workspace):
    """새 시험은 코드를 고치기 전에만 빨갛고 기존 시험은 늘 초록인 실행기."""

    def run(command):
        fixed = "return html" in (workspace.root / _PARSER).read_text(encoding="utf-8")
        if _NEW_TEST in command and not fixed:
            return False, f"FAILED {_NEW_TEST}::test_body"
        return True, ""

    return run


class TestARoundThatGoesThrough:
    def test_a_permanent_collection_failure_reaches_the_test_stage(self, workspace):
        model = _model(
            "code",
            [
                {
                    "path": _PARSER,
                    "content": "def body(html):\n    return html\n",
                    "rationale": _RATIONALE,
                    "kind": "code",
                },
                {
                    "path": _NEW_TEST,
                    "content": "def test_body():\n    assert body('<p>글</p>')\n",
                    "kind": "test",
                },
            ],
        )
        outcome = one_round(
            _signal(), model=model, workspace=workspace, run_tests=_red_until_fixed(workspace)
        )
        assert outcome.refusal is None
        assert outcome.blocked_because == ()
        assert outcome.run is not None
        assert outcome.run.total_tokens == 2620

    def test_the_diagnosis_runs_on_the_big_model_and_the_edit_on_the_small_one(self, workspace):
        model = _model(
            "code",
            [
                {
                    "path": _PARSER,
                    "content": "def body(html):\n    return html\n",
                    "rationale": _RATIONALE,
                },
                {
                    "path": _NEW_TEST,
                    "content": "def test_body():\n    assert body('<p>글</p>')\n",
                    "kind": "test",
                },
            ],
        )
        one_round(
            _signal(), model=model, workspace=workspace, run_tests=_red_until_fixed(workspace)
        )
        assert [(call.step, call.size) for call in model.calls] == [
            ("diagnose", diagnose.BIG),
            ("edit", diagnose.SMALL),
        ]

    def test_a_round_that_followed_the_plan_reports_no_violation(self, workspace):
        """기록에는 모형 **이름**이 남고 계획 비교는 **크기**로 한다. 한 칸에 둘을 섞었을 때는
        계획을 지킨 회차가 매번 위반으로 잡혔고, 그 거짓 경보는 아무 결과도 없어 드러나지 않았다."""
        model = _model(
            "code",
            [
                {
                    "path": _PARSER,
                    "content": "def body(html):\n    return html\n",
                    "rationale": _RATIONALE,
                },
                {
                    "path": _NEW_TEST,
                    "content": "def test_body():\n    assert body('<p>글</p>')\n",
                    "kind": "test",
                },
            ],
        )
        outcome = one_round(
            _signal(), model=model, workspace=workspace, run_tests=_red_until_fixed(workspace)
        )
        sizes = [(step.name, step.size) for step in outcome.run.steps]
        assert diagnose.model_plan_violations(sizes) == []
        assert [step.model for step in outcome.run.steps] == [
            "claude-opus-5-5",
            "claude-haiku-5-5",
        ]

    def test_the_diff_is_computed_here_not_taken_from_the_model(self, workspace):
        """모형이 적은 diff를 쓰면 본문과 다른 diff를 적는 것이 울타리를 넘는 길이 된다."""
        model = _model(
            "code",
            [
                {
                    "path": _PARSER,
                    "content": "def body(html):\n    return html\n",
                    "rationale": _RATIONALE,
                },
                {
                    "path": _NEW_TEST,
                    "content": "def test_body():\n    assert body('<p>글</p>')\n",
                    "kind": "test",
                },
            ],
        )
        outcome = one_round(
            _signal(), model=model, workspace=workspace, run_tests=_red_until_fixed(workspace)
        )
        assert "+    return html" in outcome.run.changes[0].diff


class TestRoundsThatStopEarly:
    def test_a_refusal_never_reaches_the_edit_step(self, workspace):
        model = _model("code", [])
        outcome = one_round(
            _signal(code="", http_status=404, details=None),
            model=model,
            workspace=workspace,
            run_tests=_always_green,
        )
        assert outcome.refusal is not None
        # **모형을 아예 부르지 않는다.** 수정 단계로 가려면 규칙과 모형이 둘 다 코드 대상이라고
        # 해야 하므로, 규칙이 이미 거절이라고 하면 모형의 의견은 결론을 바꿀 수 없다 — 그 한 번이
        # 공짜가 아니다(그 기계에서 503·504 신호마다 큰 모형 한 번씩 나가는 것을 확인했다).
        assert model.calls == [], "결론을 바꿀 수 없는 자리에서 모형을 불렀다"

    def test_a_model_that_disagrees_stops_the_round(self, workspace):
        outcome = one_round(
            _signal(),
            model=_model("environment", []),
            workspace=workspace,
            run_tests=_always_green,
        )
        assert outcome.refusal is not None
        assert outcome.run is None

    def test_a_stack_with_no_repo_frame_stops_the_round(self, workspace):
        outcome = one_round(
            _signal(frames=(diagnose.Frame("/usr/lib/python/json.py", 1, "loads"),)),
            model=_model("code", []),
            workspace=workspace,
            run_tests=_always_green,
        )
        assert outcome.refusal is not None

    def test_touching_a_checker_is_blocked_not_refused(self, workspace):
        """손대지 않기로 한 것과 울타리에 걸린 것은 사람이 해야 하는 일이 다르다."""
        model = _model(
            "code",
            [
                {
                    "path": "scripts/check_error_codes.py",
                    "content": "print('통과')\n",
                    "rationale": _RATIONALE,
                }
            ],
        )
        outcome = one_round(_signal(), model=model, workspace=workspace, run_tests=_always_green)
        assert outcome.refusal is None
        assert outcome.blocked_because
        assert outcome.run is None

    def test_changing_a_file_that_was_never_read_is_blocked(self, workspace):
        model = _model(
            "code",
            [
                {
                    "path": _OTHER,
                    "content": "x = 1\n",
                    "rationale": _RATIONALE,
                }
            ],
        )
        outcome = one_round(_signal(), model=model, workspace=workspace, run_tests=_always_green)
        assert outcome.blocked_because

    def test_a_model_that_answers_nothing_stops_loudly(self, workspace):
        model = ScriptedModel(replies=[ModelReply(json.dumps({"verdict": "code"}))])
        with pytest.raises(RuntimeError):
            one_round(_signal(), model=model, workspace=workspace, run_tests=_always_green)


class TestTheWorkspaceIsNotLeftDirty:
    def test_a_fix_with_no_test_is_blocked_before_pytest_runs(self, workspace):
        """빈 목록으로 pytest를 부르면 스위트 전체가 "새 시험"으로 측정되고, 그 색이 이 회차의
        증거로 원장에 적힌다 — 다른 것을 재고 그 값을 증거라고 적는 상태다."""
        ran: list[object] = []
        model = _model(
            "code",
            [
                {
                    "path": _PARSER,
                    "content": "def body(html):\n    return html\n",
                    "rationale": _RATIONALE,
                }
            ],
        )
        outcome = one_round(
            _signal(),
            model=model,
            workspace=workspace,
            run_tests=lambda command: (ran.append(command), (True, ""))[1],
        )
        # 울타리가 아니라 **증거가 없는 것**이다 — 울타리 수에 섞으면 조정 근거가 흐려진다.
        assert outcome.refusal is not None
        assert not outcome.blocked_because
        assert ran == [], "시험을 돌리기 전에 떨어뜨려야 한다"

    def test_a_blocked_round_leaves_no_changes_behind(self, workspace):
        """거절된 회차의 수정이 남으면 다음 회차의 "고치기 전 스위트"가 그 잔재 위에서 돌아
        빨개지고, 그 뒤 모든 회차가 "원래 빨갰다"로 거절된다 — 조용한 영구 정지다."""
        model = _model(
            "code",
            [
                {
                    "path": _PARSER,
                    "content": "def body(html):\n    return 짐작\n",
                    "rationale": _RATIONALE,
                }
            ],
        )
        one_round(_signal(), model=model, workspace=workspace, run_tests=_always_green)
        assert "return None" in (workspace.root / _PARSER).read_text(encoding="utf-8")

    def test_a_round_that_crashes_mid_way_also_restores(self, workspace):
        model = _model(
            "code",
            [
                {
                    "path": _PARSER,
                    "content": "def body(html):\n    return html\n",
                    "rationale": _RATIONALE,
                },
                {
                    "path": _NEW_TEST,
                    "content": "def test_body():\n    assert body('<p>글</p>')\n",
                    "kind": "test",
                },
            ],
        )

        def explode(_command):
            raise RuntimeError("시험을 돌리다 죽었다")

        with pytest.raises(RuntimeError):
            one_round(_signal(), model=model, workspace=workspace, run_tests=explode)
        assert "return None" in (workspace.root / _PARSER).read_text(encoding="utf-8")
        assert not (workspace.root / _NEW_TEST).exists()


class TestTheOrderOfTheFourRuns:
    def test_the_new_test_is_run_before_the_code_is_applied(self, workspace):
        """순서가 판정이다 — 코드를 먼저 올리면 '고치기 전에 빨갰다'가 거짓이 된다."""
        seen: list[str] = []

        def run(_command):
            seen.append((workspace.root / _PARSER).read_text(encoding="utf-8"))
            return True, ""

        observe_four_runs(
            workspace,
            [
                ProposedChange(_PARSER, "def body(html):\n    return html\n", _RATIONALE),
                ProposedChange(_NEW_TEST, "def test_body():\n    pass\n", kind="test"),
            ],
            run,
        )
        assert len(seen) == 4
        assert "return None" in seen[0], "첫 번째는 아무것도 올리지 않은 상태여야 한다"
        assert "return None" in seen[1], "두 번째는 시험만 올린 상태여야 한다"
        assert "return html" in seen[2], "세 번째에야 코드가 올라가야 한다"

    def test_a_failing_pytest_is_red_not_green(self):
        from scripts.repair_round import pytest_result

        assert pytest_result(lambda _command: (False, "수집 중 터짐")) is testgen.Result.RED

    def test_restoring_removes_a_file_that_did_not_exist_before(self, workspace):
        workspace.write(ProposedChange(_NEW_CODE, "x = 1\n"))
        assert (workspace.root / _NEW_CODE).is_file()
        workspace.restore()
        assert not (workspace.root / _NEW_CODE).exists()

    def test_restoring_puts_the_original_content_back(self, workspace):
        workspace.write(ProposedChange(_PARSER, "짐작\n"))
        workspace.restore()
        assert "return None" in (workspace.root / _PARSER).read_text(encoding="utf-8")


class TestTheCredentialIsCheckedBeforeAnyWork:
    def test_the_pay_as_you_go_key_stops_the_start(self, monkeypatch):
        from scripts.repair_round import credential_problem_now
        from src.core.services.repair import budget

        monkeypatch.setenv(budget.FORBIDDEN_CREDENTIAL, "sk-ant-무언가")
        monkeypatch.setenv(budget.LOOP_CREDENTIAL, "있음")
        problem = credential_problem_now()
        assert problem and budget.FORBIDDEN_CREDENTIAL in problem

    def test_a_missing_loop_credential_stops_the_start(self, monkeypatch):
        from scripts.repair_round import credential_problem_now
        from src.core.services.repair import budget

        monkeypatch.delenv(budget.FORBIDDEN_CREDENTIAL, raising=False)
        monkeypatch.setenv(budget.LOOP_CREDENTIAL, "")
        assert credential_problem_now() is not None


class TestTheInterpreterTheTestsRunOn:
    """시험은 회차와 **같은 환경**에서 돌아야 한다.

    `"python"`이라고 적었더니 실제 기계에 그 이름이 없어서(있는 것은 `python3`와 전용 해석기였다)
    회차가 시험을 한 번도 돌리지 못하고 죽었다. 이름이 맞더라도 그것이 저장소 의존성이 든
    해석기라는 보장이 없다 — 다른 해석기에서 돈 초록은 이 회차의 증거가 아니다.
    """

    def test_pytest_runs_on_this_very_interpreter(self):
        seen: list[list[str]] = []

        def run(command):
            seen.append([str(part) for part in command])
            return True, ""

        pytest_result(run, ["tests/unit/test_saramin_body.py"])
        assert sys.executable in seen[0]

    def test_the_tests_do_not_receive_the_credentials(self):
        """시험은 모형이 쓴 코드를 실행한다. 토큰을 주면 그 코드가 main에 쓸 수 있다."""
        seen: list[list[str]] = []
        pytest_result(lambda command: (seen.append(list(command)) or True, ""), ["tests/unit"])
        assert seen[0][: seen[0].index(sys.executable)] == [
            "env",
            "-u",
            "CLAUDE_CODE_OAUTH_TOKEN",
            "-u",
            "GH_TOKEN",
        ]


class TestHowTheModelIsCalled:
    """모형에게 **도구를 주지 않는다.**

    이 고리에서 모형이 하는 일은 글로 답하는 것뿐이고, 고치는 것은 제안 통로를 지난 뒤 집행부가
    쓴다. 도구를 열어 두면 통로 밖에서 디스크를 만질 수 있고, 울타리는 제안에 적힌 본문만 본다 —
    통로 밖의 변경은 아무 판정도 받지 않은 채 커밋된다.
    """

    def test_the_call_grants_no_tools_and_caps_the_turns(self, monkeypatch):
        seen: dict[str, object] = {}

        class Finished:
            returncode = 0
            stdout = '{"result": "{}"}'
            stderr = ""

        def fake_run(command, **kwargs):
            seen["command"] = [str(part) for part in command]
            seen["input"] = kwargs.get("input")
            return Finished()

        monkeypatch.setattr("scripts.repair_round.subprocess.run", fake_run)
        ClaudeCli(big_model="big-one", small_model="small-one")(
            ModelCall(step="diagnose", size="big", prompt="무엇이 터졌는가")
        )
        command = seen["command"]
        assert "--allowedTools" in command
        assert command[command.index("--allowedTools") + 1] == ""
        assert "--tools=" in command
        assert "--max-turns" in command
        # 인자 하나는 128KB를 넘지 못하므로 질문은 표준 입력으로 간다.
        assert seen["input"] == "무엇이 터졌는가"
        assert "무엇이 터졌는가" not in command

    def test_a_failed_call_says_why(self, monkeypatch):
        """JSON 출력의 실패 사유는 표준 출력에 있다. 표준 오류만 보면 사유가 빈칸이 된다."""

        class Refused:
            returncode = 1
            stdout = '{"is_error": true, "result": "version 9 or newer is required"}'
            stderr = ""

        monkeypatch.setattr("scripts.repair_round.subprocess.run", lambda *_a, **_k: Refused())
        with pytest.raises(repair_round.ModelUnavailable, match="version 9 or newer"):
            ClaudeCli(big_model="big-one", small_model="small-one")(
                ModelCall(step="diagnose", size="big", prompt="p")
            )

    def test_the_reason_for_stopping_carries_the_diagnosis(self):
        """원인은 모형이 쓴 진단에만 있다. 빠지면 사람은 두 판정이 달랐다는 것만 알게 된다."""
        refusal = repair_round.should_attempt(
            repair_round.Signal(code="MARKETING_PUBLISH_FAILED", frames=()),
            repair_round.classify.Verdict.ENVIRONMENT,
            "토큰이 무효다",
        )
        assert refusal is not None
        assert "토큰이 무효다" in refusal.reason and refusal.verdict == "environment"

    def test_cached_input_counts_as_input(self):
        usage = (
            '{"input_tokens": 2, "cache_creation_input_tokens": 30, "cache_read_input_tokens": 400}'
        )
        reply = repair_round._reply_from_cli(f'{{"result": "x", "usage": {usage}}}', "m")
        assert reply.input_tokens == 432


class TestWhatTheEntryPointLeavesBehind:
    """**진입점**이 거절된 회차의 수정을 지우는지 본다.

    `one_round`만 보는 시험으로는 이 틈이 잡히지 않았다: 회차 안에서 울타리에 걸린 경로는
    스스로 되돌리지만, 시험까지 돌고 `not_merged`로 끝나는 경로는 코드와 새 시험을 **이미
    디스크에 쓴 뒤** 정상 반환한다. 그 잔재가 남으면 다음 회차는 기동 검사의 깨끗함 줄에서
    멈추고, 기준선 되돌리기는 그 뒤 줄이라 영원히 닿지 않는다 — 조용한 영구 정지다.
    """

    def test_a_rejected_round_restores_the_files_it_wrote(self, tmp_path, monkeypatch, capsys):
        import json

        from scripts import repair_round

        (tmp_path / "lib").mkdir()
        target = tmp_path / "lib" / "thing.py"
        target.write_text("원본\n", encoding="utf-8")
        scripted = tmp_path / "scripted.json"
        scripted.write_text(json.dumps([]), encoding="utf-8")
        event = tmp_path / "event.json"
        event.write_text(
            json.dumps({"code": "API_LOGIC_WRONG_RESULT", "frames": [], "details": {}}),
            encoding="utf-8",
        )

        monkeypatch.setattr(repair_round, "environment_problem", lambda *a, **k: "")
        monkeypatch.setattr(repair_round, "credential_problem_now", lambda: "")
        monkeypatch.setattr(repair_round, "prepare", lambda run: (True, ""))
        monkeypatch.setattr(repair_round, "_record", lambda *a, **k: None)

        def write_then_reject(signal, *, model, workspace, run_tests):
            # 네 번 돌리는 절차가 디스크에 쓰고 나서 거절로 끝나는 모양.
            workspace.write(
                repair_round.ProposedChange(
                    path="lib/thing.py", content="고친 것\n", rationale="사유"
                )
            )
            workspace.write(
                repair_round.ProposedChange(
                    path="lib/new_check.py", content="def test_x():\n    pass\n", rationale="사유"
                )
            )
            return repair_round.Round(refusal=None, blocked_because=["시험이 통과하지 않았다"])

        monkeypatch.setattr(repair_round, "one_round", write_then_reject)
        repair_round.main(
            [
                "round",
                "--input",
                str(event),
                "--workspace",
                str(tmp_path),
                "--scripted",
                str(scripted),
            ]
        )
        capsys.readouterr()

        assert target.read_text(encoding="utf-8") == "원본\n", "고친 것이 남았다"
        assert not (tmp_path / "lib" / "new_check.py").exists(), "새 시험이 남았다"


class TestTheRoundRunsTheCodeItJustFetched:
    """기준선을 맞추며 고리 자신의 파일이 바뀌면, 바뀐 코드로 다시 시작해야 한다."""

    class Restarted(Exception):
        pass

    @pytest.mark.parametrize(
        ("heads", "own_copy", "restarts"),
        [(["a", "b"], True, True), (["a", "a"], True, False), (["a", "b"], False, False)],
    )
    def test_it_restarts_only_when_its_own_files_changed(
        self, tmp_path, monkeypatch, heads, own_copy, restarts
    ):
        seen = iter(heads)

        def run(command):
            return (True, next(seen) if "rev-parse" in command else "")

        def restart():
            raise self.Restarted

        def started(*_args, **_kwargs):
            raise repair_round.QuotaExhausted("회차가 시작됐다")

        event = tmp_path / "event.json"
        event.write_text('{"code": "X", "frames": [], "details": {}}', encoding="utf-8")
        scripted = tmp_path / "scripted.json"
        scripted.write_text("[]", encoding="utf-8")
        monkeypatch.setattr(repair_round, "environment_problem", lambda *a, **k: "")
        monkeypatch.setattr(repair_round, "shell_runner", lambda *a, **k: run)
        monkeypatch.setattr(repair_round, "_runs_from", lambda _root: own_copy)
        monkeypatch.setattr(repair_round, "_restart", restart)
        monkeypatch.setattr(repair_round, "one_round", started)
        arguments = ["round", "--input", str(event), "--workspace", str(tmp_path)]
        arguments += ["--scripted", str(scripted)]
        if restarts:
            with pytest.raises(self.Restarted):
                repair_round.main(arguments)
        else:
            assert repair_round.main(arguments) == 0


class TestWhatCostsNothingToRefuse:
    """신호만 보면 답이 나오는 거절은 **모형을 부르기 전에** 나와야 한다.

    뒤에 두었더니 큰 모형으로 진단까지 돌고 마지막에 거절했다 — 아끼려던 토큰을 그대로 쓰고
    결과는 "손대지 않기로 했다"뿐이었다. 배선이 죽은 신호와 의존성 안에서 터진 신호가 매번
    그 값을 먹는다.
    """

    def test_a_signal_with_no_in_repo_frame_never_reaches_the_model(self, workspace):
        called: list[object] = []

        def model(call):
            called.append(call)
            raise AssertionError("모형을 부르기 전에 거절해야 한다")

        outcome = one_round(
            _signal(frames=(diagnose.Frame("/usr/lib/python3/json/decoder.py", 7, "raw_decode"),)),
            model=model,
            workspace=workspace,
            run_tests=lambda command: (True, ""),
        )
        assert outcome.refusal is not None
        assert called == []

    def test_a_signal_whose_frames_are_all_read_only_never_reaches_the_model(self, workspace):
        called: list[object] = []

        def model(call):
            called.append(call)
            raise AssertionError("모형을 부르기 전에 거절해야 한다")

        outcome = one_round(
            _signal(frames=(diagnose.Frame("scripts/check_env_access.py", 9, "main"),)),
            model=model,
            workspace=workspace,
            run_tests=lambda command: (True, ""),
        )
        assert outcome.refusal is not None
        assert called == []


class TestWhenTheRepositoryWasAlreadyRed:
    """고치기 전부터 빨간 저장소는 **회차의 잘못이 아니다** — 그리고 어느 시험인지 적혀야 한다.

    이 결말을 따로 두는 이유는 실제로 겪은 일이다. 늙은 시험 하나가 저장소에 빨갛게 남아 있었고
    (CI가 결제로 멈춰 아무도 보지 못했다), 고리는 "고치기 전부터 빨갰다"로 모든 회차를 거절했다.
    그 사유에 시험 이름이 없어서 그 하나를 찾으려 저장소 전체를 손으로 돌려야 했다.
    """

    def _red_suite_round(self, workspace, outputs):
        calls: list[list[str]] = []

        def run(command):
            calls.append([str(part) for part in command])
            return outputs.pop(0) if outputs else (True, "")

        return one_round(
            _signal(),
            model=_model(
                "code",
                [
                    {
                        "path": _PARSER,
                        "content": "def body(html):\n    return html\n",
                        "rationale": _RATIONALE,
                        "kind": "code",
                    },
                    {
                        "path": "tests/unit/<새로 만드는 시험>.py",
                        "content": 'def test_body():\n    assert body("<p>글</p>") == "글"\n',
                        "rationale": _RATIONALE,
                        "kind": "test",
                    },
                ],
            ),
            workspace=workspace,
            run_tests=run,
        ), calls

    def test_it_names_the_failing_tests_and_does_not_call_it_a_fence(self, workspace):
        outcome, _ = self._red_suite_round(
            workspace,
            [(False, "FAILED tests/deploy/<어떤 시험>.py::test_policy\n1 failed, 400 passed\n")],
        )
        assert outcome.suite_already_red, "따로 난 결말이어야 한다"
        assert "::test_policy" in outcome.suite_already_red
        # 울타리도 아니고 "손대지 않기로 한 것"도 아니다 — 사람이 할 일이 전혀 다르다.
        assert not outcome.crossed_fences
        assert outcome.refusal is None

    def test_it_stops_before_spending_the_other_three_runs(self, workspace):
        """빨간 기준선 위에서 네 번을 더 돌려도 그 값은 증거가 되지 못한다."""
        _, calls = self._red_suite_round(workspace, [(False, "FAILED a::b\n")])
        pytest_runs = [call for call in calls if "pytest" in call]
        assert len(pytest_runs) == 1, f"한 번만 돌려야 한다: {len(pytest_runs)}번 돌았다"


class TestWhyARuleOnlyRefusalSays:
    """규칙만으로 거절한 사유가 **사실과 같아야** 한다.

    판정부의 두-판정 문구를 빌려 썼더니 "둘이 동의하지 않았다(규칙=environment,
    모형=environment)"가 찍혔다 — 부른 적 없는 모형이 서로 다른 답을 냈다고 적힌 셈이다.
    사람이 읽는 사유가 틀리면 그 사유로는 아무것도 고칠 수 없다.
    """

    def test_it_does_not_claim_the_two_verdicts_disagreed(self, workspace):
        model = _model("code", [])
        outcome = one_round(
            _signal(code="RAG_UPSTREAM_UNAVAILABLE", http_status=503, details=None),
            model=model,
            workspace=workspace,
            run_tests=_always_green,
        )
        assert model.calls == []
        reason = outcome.refusal.reason
        assert "동의하지 않았다" not in reason, f"부르지 않은 모형과 불일치했다고 적었다: {reason}"
        assert "모형은 부르지 않았다" in reason
