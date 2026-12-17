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


def _run(root, *edit_replies: str):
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
        run_tests=lambda _command: (True, ""),
    )
    return outcome, model


_GOOD = _reply(
    {
        "path": _TARGET,
        "edits": [{"old": "return None", "new": "return html"}],
        "rationale": _RATIONALE,
    },
    {"path": _NEW_TEST, "content": "def test_body():\n    assert body('<p>글</p>')\n"},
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


def test_an_unusable_proposal_is_asked_again_with_the_reason(root):
    broken = _reply({"path": _TARGET, "edits": [{"old": "없는 글", "new": "x"}]})
    outcome, model = _run(root, broken, _GOOD)

    assert outcome.run is not None
    assert "파일에 0번 나온다" in model.calls[2].prompt


def test_a_second_unusable_proposal_ends_the_round(root):
    outcome, model = _run(root, "답이 아니다", "역시 아니다")

    assert outcome.refusal is not None
    assert len(model.calls) == 3
    assert "return None" in (root / _TARGET).read_text(encoding="utf-8")
