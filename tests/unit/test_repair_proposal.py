"""
모형에 보내는 맥락과 돌려받은 수정안을 파일에 적용하는 규칙(`scripts/repair_round.py`)을 고정한다.

여기가 틀리면 고리는 고장을 보지 못한 채 고치거나, 보여 주지 않은 코드를 지운다.
"""

import json

import pytest

from scripts import repair_round
from scripts.repair_round import (
    ModelReply,
    ProposalUnusable,
    ScriptedModel,
    Signal,
    Workspace,
    one_round,
    proposal_from_reply,
    read_context,
    signal_from_event,
)
from src.core.services.repair import diagnose

_TARGET = "src/collectors/job/saramin/parser.py"
_NEW_TEST = "tests/unit/test_saramin_body.py"
_TEST_BODY = (
    "from src.collectors.job.saramin.parser import body\n\n\n"
    "def test_body():\n    assert body('<p>글</p>')\n"
)
_RATIONALE = "본문 선택자가 바뀐 구조에서 아무것도 찾지 못해 터진 자리를 고친다"


@pytest.fixture()
def root(tmp_path):
    target = tmp_path / _TARGET
    target.parent.mkdir(parents=True)
    target.write_text("def body(html):\n    return None\n", encoding="utf-8")
    return tmp_path


def _reply(*changes: dict) -> str:
    return json.dumps({"changes": list(changes)}, ensure_ascii=False)


def _big_file(root) -> str:
    lines = [f"value_{number} = {number}  # {'x' * 40}\n" for number in range(2000)]
    text = "".join(lines)
    assert len(text) > repair_round.MAX_CONTEXT_CHARS
    (root / _TARGET).write_text(text, encoding="utf-8")
    return text


def test_a_large_file_shows_the_failing_line(root):
    _big_file(root)
    frames = [diagnose.Frame(_TARGET, 1500, "body")]
    shown = read_context(root, [_TARGET], frames)[_TARGET]

    assert "value_0 = " in shown
    assert "value_1499 = " in shown
    assert "value_1000 = " not in shown
    assert "생략" in shown
    assert len(shown) < repair_round.MAX_CONTEXT_CHARS * 1.1


def test_files_past_the_total_limit_are_left_out(root, monkeypatch):
    other = "src/collectors/job/saramin/client.py"
    (root / other).write_text("x = 1\n" * 100, encoding="utf-8")
    monkeypatch.setattr(repair_round, "MAX_TOTAL_CONTEXT_CHARS", 100)

    assert list(read_context(root, [_TARGET, other])) == [_TARGET]


def test_edits_change_only_what_they_name(root):
    [change] = proposal_from_reply(
        _reply({"path": _TARGET, "edits": [{"old": "return None", "new": "return html"}]}), root
    )
    assert change.content == "def body(html):\n    return html\n"


def test_changes_to_one_file_can_come_in_parts(root):
    [change] = proposal_from_reply(
        _reply(
            {"path": _TARGET, "edits": [{"old": "html", "new": "text"}], "rationale": "이름"},
            {"path": _TARGET, "edits": [{"old": "None", "new": "text"}], "rationale": "반환"},
        ),
        root,
    )
    assert change.content == "def body(text):\n    return text\n"
    assert change.rationale == "이름\n반환"


@pytest.mark.parametrize("old", ["없는 글", "", "n"])
def test_an_edit_that_does_not_name_one_place_is_unusable(root, old):
    with pytest.raises(ProposalUnusable):
        proposal_from_reply(_reply({"path": _TARGET, "edits": [{"old": old, "new": "x"}]}), root)


def test_a_partly_shown_file_cannot_be_replaced_whole(root):
    """보여 주지 않은 부분이 사라지는 변경이다."""
    _big_file(root)
    with pytest.raises(ProposalUnusable, match="일부만"):
        proposal_from_reply(_reply({"path": _TARGET, "content": "x = 1\n"}), root)


def test_the_path_decides_what_is_a_test(root):
    [change] = proposal_from_reply(
        _reply({"path": _NEW_TEST, "content": "def test_x():\n    assert 1 + 1 == 2\n"}), root
    )
    assert change.kind == "test"


def _signal() -> Signal:
    return signal_from_event(
        {
            "code": "COLLECTION_ROUND",
            "message": "원격으로 보낼 수 없는 글자",
            "frames": [
                {"file": _TARGET, "line": 2, "function": "body"},
                {"file": "scripts/orchestration/remote.py", "line": 1, "function": "fence"},
            ],
        }
    )


def _red_until_fixed(root):
    """새 시험은 코드를 고치기 전에만 빨갛고 기존 시험은 늘 초록인 실행기."""

    def run(command):
        fixed = "return html" in (root / _TARGET).read_text(encoding="utf-8")
        return (False, f"FAILED {_NEW_TEST}") if _NEW_TEST in command and not fixed else (True, "")

    return run


def _run(root, *edit_replies: str, run_tests=None):
    model = ScriptedModel(
        replies=[
            ModelReply(json.dumps({"verdict": "code", "why": "선택자가 맞지 않는다"})),
            *[ModelReply(text) for text in edit_replies],
        ]
    )
    outcome = one_round(
        _signal(),
        model=model,
        workspace=Workspace(root=root),
        run_tests=run_tests or _red_until_fixed(root),
    )
    return outcome, model


_GOOD = _reply(
    {
        "path": _TARGET,
        "edits": [{"old": "return None", "new": "return html"}],
        "rationale": _RATIONALE,
    },
    {"path": _NEW_TEST, "content": _TEST_BODY},
)


def test_the_model_sees_the_message_and_what_it_cannot_change(root):
    remote = root / "scripts/orchestration/remote.py"
    remote.parent.mkdir(parents=True)
    remote.write_text("FORBIDDEN = ()\n", encoding="utf-8")
    _, model = _run(root, _GOOD)

    for call in model.calls:
        assert "원격으로 보낼 수 없는 글자" in call.prompt
        assert "scripts/orchestration/remote.py (읽기 전용)" in call.prompt
    assert "`dags/`" in model.calls[1].prompt


def test_the_change_is_formatted_before_it_is_tested(root):
    """서식이 어긋나면 시험을 통과한 수정도 PR의 CI에서 막힌다."""
    change = repair_round.ProposedChange(_TARGET, "import os\nx = {'a':1}\n", _RATIONALE)

    assert repair_round.tidied(root, change).content == 'x = {"a": 1}\n'


@pytest.mark.parametrize("content", ["def broken(:\n", "print(undefined_name)\n"])
def test_what_the_formatter_cannot_fix_goes_back_to_the_model(root, content):
    bad = _reply({"path": _TARGET, "content": content, "rationale": _RATIONALE})
    outcome, model = _run(root, bad, _GOOD)

    assert outcome.run is not None
    assert "서식 검사를 통과하지 못한다" in model.calls[2].prompt


def test_an_unusable_proposal_is_asked_again_with_the_reason(root):
    broken = _reply({"path": _TARGET, "edits": [{"old": "없는 글", "new": "x"}]})
    outcome, model = _run(root, broken, _GOOD)

    assert outcome.run is not None
    assert "파일에 0번 나온다" in model.calls[2].prompt


def test_a_round_stops_asking_after_the_last_retry(root):
    answers = ["답이 아니다"] * (repair_round.MAX_EDIT_RETRIES + 1)
    outcome, model = _run(root, *answers)

    assert outcome.refusal is not None
    assert len(model.calls) == 1 + len(answers)
    assert "return None" in (root / _TARGET).read_text(encoding="utf-8")


_BROKEN_TEST = "tests/unit/test_saramin_parsing.py"


def _breaks_an_old_test(root, seen):
    """고친 뒤에 기존 시험 하나가, 그 시험의 준비 단계를 맞추기 전까지 빨간 실행기."""
    healthy = _red_until_fixed(root)

    def run(command):
        seen.append(list(command))
        fixed = "return html" in (root / _TARGET).read_text(encoding="utf-8")
        adjusted = "ready" in (root / _BROKEN_TEST).read_text(encoding="utf-8")
        if fixed and not adjusted and _NEW_TEST not in command:
            return False, f"FAILED {_BROKEN_TEST}::test_old - KeyError: 'status'"
        return healthy(command)

    return run


@pytest.fixture()
def old_test(root):
    target = root / _BROKEN_TEST
    target.parent.mkdir(parents=True)
    target.write_text(
        "FAKE = {}\n\n\ndef test_old():\n    assert len(FAKE) < 2\n", encoding="utf-8"
    )
    return target


def test_a_fix_that_breaks_an_old_test_is_asked_again_with_that_test(root, old_test):
    adjusting = json.loads(_GOOD)["changes"] + [
        {
            "path": _BROKEN_TEST,
            "edits": [{"old": "FAKE = {}", "new": 'FAKE = {"ready": True}'}],
            "rationale": "새 호출이 읽는 값을 가짜 응답에 더한다 — 단정은 그대로 둔다",
        }
    ]
    seen: list[list[str]] = []
    outcome, model = _run(
        root, _GOOD, _reply(*adjusting), run_tests=_breaks_an_old_test(root, seen)
    )

    asked = model.calls[2].prompt
    assert "KeyError: 'status'" in asked and "assert len(FAKE) < 2" in asked
    assert outcome.run is not None and outcome.run.tests_passed and outcome.run.revert_went_red
    whole_suite_before_fix = seen[0]
    assert seen.count(whole_suite_before_fix) == 3, "기준선의 전체 시험은 한 번만 돌린다"


def test_a_fix_that_keeps_breaking_old_tests_names_them(root, old_test):
    answers = [_GOOD] * (repair_round.MAX_EDIT_RETRIES + 1)
    outcome, _ = _run(root, *answers, run_tests=_breaks_an_old_test(root, []))
    payload = repair_round._round_payload(outcome)

    assert payload["action"] == "not_merged"
    assert f"{_BROKEN_TEST}::test_old" in payload["failing_tests"]


_CODE_VERDICT = json.dumps({"verdict": "code", "why": "선택자가 맞지 않는다"})


@pytest.mark.parametrize(
    "unreadable",
    ["<tool_call>파일을 읽는다</tool_call>", '{"verdict": ', '{"verdict": "maybe"}', "{}"],
)
def test_an_unreadable_diagnosis_is_asked_again_with_the_reason(root, unreadable):
    model = ScriptedModel(replies=[ModelReply(text) for text in (unreadable, _CODE_VERDICT, _GOOD)])
    outcome = one_round(
        _signal(), model=model, workspace=Workspace(root=root), run_tests=_red_until_fixed(root)
    )

    assert outcome.run is not None
    assert [call.size for call in model.calls[:2]] == [model.calls[0].size] * 2
    assert "읽을 수 없었다" in model.calls[1].prompt


def test_a_diagnosis_that_stays_unreadable_ends_the_round_without_a_crash(root):
    model = ScriptedModel(replies=[ModelReply("답이 아니다")] * 2)

    outcome = one_round(
        _signal(), model=model, workspace=Workspace(root=root), run_tests=_red_until_fixed(root)
    )

    assert outcome.refusal is not None and "진단을 읽을 수 없다" in outcome.refusal.reason
    assert len(model.calls) == 2
