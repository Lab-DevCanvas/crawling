"""저장한 순위를 다시 재는 도구. 문서에 적은 숫자가 저장한 자료에서 그대로 나와야 한다."""

import json
import sys
from statistics import fmean

import pytest

from scripts import score_search_runs as tool

RECORDED = json.loads(tool.RUNS.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("name", "split", "documented"),
    [
        ("decision-ranked", "test", 0.795),
        ("scoped-candidates", "test", 0.658),
        ("decision-ranked+words-only", "test", 0.716),
        ("words-only", "fresh", 0.334),
        ("decision-ranked+bge-m3", "fresh", 0.895),
    ],
)
def test_the_documented_scores_come_out_of_the_recorded_runs(name, split, documented):
    questions = tool.load_questions(tool.DATASET)
    tool.undo_regrading(questions, RECORDED["regraded"])
    found = tool.scores(RECORDED["runs"][name], questions, split)
    assert fmean(found.values()) == pytest.approx(documented, abs=0.0006)


def test_every_recorded_question_is_in_the_dataset():
    questions = tool.load_questions(tool.DATASET)
    for run in RECORDED["runs"].values():
        assert run.keys() <= questions.keys()


def test_a_question_without_a_right_answer_is_not_scored():
    questions = {"q": {"split": "test", "grades": {"a": 1}}}
    assert tool.scores({"q": ["a"]}, questions, "test") == {}


def test_the_difference_uses_only_shared_questions():
    mean, low, high = tool.difference({"a": 1.0, "b": 0.5, "c": 0.0}, {"a": 0.5, "b": 0.0})
    assert (mean, low, high) == (0.5, 0.5, 0.5)
    with pytest.raises(ValueError):
        tool.difference({"a": 1.0}, {"b": 1.0})


def test_an_unknown_run_name_is_refused(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["score", "--compare", "없는조합", "words-only"])
    assert tool.main() == 2
    assert "없는조합" in capsys.readouterr().out
