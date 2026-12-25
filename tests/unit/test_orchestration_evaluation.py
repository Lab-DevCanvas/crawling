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
    run_variants,
)
from src.core.services.evaluation.dataset_catalog import load_catalog
from src.core.services.evaluation.datasets import DatasetError, load_from_file, parse_jsonl
from src.shared.config.settings import CRAWLING_ROOT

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


# ---------------------------------------------------------------------------
# 조합 **하나**를 돌리는 길과, 라벨이 있을 때만 재는 지표
# ---------------------------------------------------------------------------
def test_one_variant_produces_the_same_shape_as_many():
    """아래쪽(파일·요약·화면)이 받는 모양이 같아야 한다 — 갈라 두면 한쪽만 비는 실패가 생긴다."""
    questions = [Question("q1", "질문")]

    single = run_variants(["baseline"], questions, lambda name, q: {"status": "ok", "count": 0})
    many = run_variants(
        ["baseline", "keyword-only"], questions, lambda name, q: {"status": "ok", "count": 0}
    )

    assert set(single) == set(many)
    assert single["questions"] == many["questions"] == 1


def test_the_same_variant_twice_is_refused():
    """ "차이 없음"이 나오는데 그것은 조합이 같다는 뜻이 아니라 같은 것을 두 번 돌렸다는 뜻이다."""
    with pytest.raises(EvaluationError, match="두 번"):
        run_variants(["baseline", "baseline"], [Question("q", "질문")], lambda name, q: {})


def test_an_empty_variant_list_is_refused():
    with pytest.raises(EvaluationError, match="돌릴 조합이 없다"):
        run_variants([], [Question("q", "질문")], lambda name, q: {})


def test_unlabelled_questions_get_no_score():
    """라벨 없는 질문을 0점으로 세면 "아직 안 붙였다"가 "그 조합이 틀렸다"로 보인다."""
    record = run_variants(
        ["baseline"], [Question("q", "질문")], lambda name, q: {"selected": ["a"]}
    )

    assert "scores" not in record


def test_expected_ids_are_counted_when_present():
    questions = [
        Question("q1", "둘 다 나와야", ("a", "b")),
        Question("q2", "비어야", ()),
    ]

    record = run_variants(
        ["baseline"],
        questions,
        lambda name, q: {"selected": ["a", "c"]} if q.id == "q1" else {"selected": []},
    )

    score = record["scores"]["baseline"]
    assert score["expected_total"] == 2
    assert score["found"] == 1
    assert score["empty_expected"] == 1
    assert score["correctly_empty"] == 1


def test_a_failed_answer_counts_as_choosing_nothing():
    """실패한 답은 **아무것도 고르지 않은 것**으로 센다 — 지표가 터지면 회차 전체를 잃는다."""
    record = run_variants(
        ["baseline"], [Question("q", "질문", ("a",))], lambda name, q: {"error": "Timeout"}
    )

    assert record["scores"]["baseline"]["found"] == 0


def test_a_good_item_at_the_top_scores_higher_than_at_the_bottom():
    question = Question("q", "질문", ("a",), grades={"a": 3, "b": 1, "c": 0})
    order = {"위": ["a", "b", "c"], "아래": ["c", "b", "a"], "없음": []}
    scores = run_variants(list(order), [question], lambda name, q: {"selected": order[name]})[
        "scores"
    ]
    assert scores["위"]["ndcg"] == 1.0
    assert 0 < scores["아래"]["ndcg"] < 1
    assert scores["없음"]["ndcg"] == 0


def test_without_grades_or_a_right_answer_the_ranking_is_not_scored():
    ungraded = Question("q1", "질문", ("a",))
    nothing_right = Question("q2", "질문", (), grades={"a": 0})
    for question in (ungraded, nothing_right):
        record = run_variants(["조합"], [question], lambda name, q: {"selected": ["a"]})
        assert record["scores"]["조합"]["ndcg"] is None


def test_the_graded_dataset_agrees_with_itself():
    """등급과 기대 답이 어긋나면 두 점수가 서로 다른 말을 한다."""
    declared = load_catalog().get("search-graded-2026-12")
    rows = load_from_file(CRAWLING_ROOT / declared.path)
    assert len({row.text for row in rows}) == len(rows) == 127
    for row in rows:
        assert set(row.expected_ids or ()) == {
            item for item, grade in row.grades.items() if grade >= 2
        }


@pytest.mark.parametrize("grades", ['{"a": 4}', '{"a": true}', '["a"]'])
def test_a_wrong_grade_is_refused(grades):
    with pytest.raises(DatasetError, match="grades"):
        parse_jsonl([f'{{"id": "q", "question": "질문", "grades": {grades}}}'])
