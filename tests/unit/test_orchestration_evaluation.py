"""
변형 비교의 계약.

이 모듈이 틀리면 비교표가 **정상으로 보이면서 틀린 결론**을 내놓는다 — "두 조합에 차이가 없다"는
말은 조합이 실제로 갈리지 않았을 때도 나온다. 그것이 이 작업에서 가장 알아채기 어려운 실패다.
"""

from __future__ import annotations

import pytest

from scripts.orchestration.evaluation import (
    EvaluationError,
    Question,
    compare,
    comparison_problem,
    evaluation_failure_reason,
)

# ---------------------------------------------------------------------------
# 비교표의 모양
# ---------------------------------------------------------------------------
_QUESTIONS = [Question(id="a", text="하나"), Question(id="b", text="둘")]


def _fake(name: str, question: Question) -> dict[str, object]:
    return {"variant": name, "question": question.id}


def test_answers_are_paired_per_question():
    """변형별로 따로 쌓으면 읽는 사람이 머릿속에서 짝을 맞춰야 한다."""
    comparison = compare(["a변형", "b변형"], _QUESTIONS, _fake)

    rows = comparison["comparisons"]
    assert [row["question_id"] for row in rows] == ["a", "b"]
    assert set(rows[0]["answers"]) == {"a변형", "b변형"}


def test_comparing_one_variant_is_refused():
    with pytest.raises(EvaluationError, match="둘 미만"):
        compare(["하나뿐"], _QUESTIONS, _fake)


def test_comparing_a_variant_with_itself_is_refused():
    """같은 변형을 두 번 돌리면 "차이 없음"이 나오는데, 조합이 같다는 뜻이 아니다."""
    with pytest.raises(EvaluationError, match="같은 변형이 두 번"):
        compare(["같음", "같음"], _QUESTIONS, _fake)


# ---------------------------------------------------------------------------
# 의심할 이유 — 가장 알아채기 어려운 실패
# ---------------------------------------------------------------------------
def test_identical_answers_everywhere_are_flagged():
    """**조합이 실제로 갈리지 않았을 때 이 모양이 나온다.** 비교표는 정상으로 보인다."""
    same = compare(["a변형", "b변형"], _QUESTIONS, lambda name, q: {"answer": q.id})

    assert "모든 질문" in comparison_problem(same)


def test_differing_answers_are_not_flagged():
    assert comparison_problem(compare(["a변형", "b변형"], _QUESTIONS, _fake)) == ""


def test_a_partial_difference_is_not_flagged():
    """한 질문에서만 달라도 조합은 갈린 것이다 — 그걸 의심으로 두면 경고가 늘 켜진다."""

    def mixed(name: str, question: Question) -> dict[str, object]:
        return {"answer": question.id if question.id == "a" else name}

    assert comparison_problem(compare(["a변형", "b변형"], _QUESTIONS, mixed)) == ""


def test_a_comparison_without_rows_is_flagged():
    assert comparison_problem({"comparisons": []}) != ""


def test_a_row_missing_a_variant_is_flagged():
    """한 변형의 답이 빠지면 비교가 아니라 한쪽 기록이다."""
    broken = {"comparisons": [{"question_id": "a", "answers": {"하나뿐": {}}}]}

    assert "짝지어지지 않았다" in comparison_problem(broken)


# ---------------------------------------------------------------------------
# 돌았는지와 좋은지를 가른다
# ---------------------------------------------------------------------------
def test_a_failed_run_is_a_failure():
    assert "2" in evaluation_failure_reason({"exit_code": 2})


def test_a_clean_run_is_not_a_failure():
    assert evaluation_failure_reason({"exit_code": 0}) == ""


def test_the_verdict_says_nothing_about_quality():
    """품질 판정은 사람이 한다 — 점수를 매기면 그 점수에 맞추는 평가가 된다."""
    record = {"exit_code": 0, "output": "두 조합의 답이 크게 다르다"}

    assert evaluation_failure_reason(record) == ""
