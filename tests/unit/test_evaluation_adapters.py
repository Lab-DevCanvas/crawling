"""외부 평가 도구를 끼우는 경계의 계약. 근거는 docs/evaluation-platform.md 6절."""

from __future__ import annotations

from collections.abc import Sequence

from src.core.services.evaluation.adapters import AnswerSample, ExternalJudge, build_samples
from src.core.services.evaluation.rag import QuestionOutcome
from src.shared.config.golden_set import GoldenQuestion


def _gold(**fields: object) -> GoldenQuestion:
    base: dict[str, object] = {
        "id": "q1",
        "text": "지원 자격은?",
        "expects_empty": False,
        "gating": True,
        "relevant": frozenset({"b", "a"}),
        "irrelevant": frozenset(),
        "unjudged": frozenset(),
    }
    return GoldenQuestion(**{**base, **fields})  # type: ignore[arg-type]


def test_sample_is_built_from_the_outcome_and_the_golden_labels():
    """외부 도구가 요구하는 네 가지가 한 표본에 빠짐없이 모여야 한다."""
    outcome = QuestionOutcome(
        question_id="q1", returned=("a",), answer_text="만 34세 이하", contexts=("구절 하나",)
    )

    [sample] = build_samples([outcome], {"q1": _gold()})

    assert sample == AnswerSample(
        question="지원 자격은?",
        answer="만 34세 이하",
        contexts=("구절 하나",),
        ground_truth=("a", "b"),
    )


def test_ground_truth_comes_from_the_golden_set_not_the_outcome():
    """회차가 자기 정답을 넘기게 두면 회차가 자기를 채점한다."""
    outcome = QuestionOutcome(question_id="q1", returned=("z",), relevant=frozenset({"z"}))

    [sample] = build_samples([outcome], {"q1": _gold()})

    assert sample.ground_truth == ("a", "b")


def test_a_question_missing_from_the_golden_set_is_kept_without_ground_truth():
    """표본을 버리면 그 질문이 평가에서 조용히 빠진다."""
    [sample] = build_samples([QuestionOutcome(question_id="q9", returned=())], {})

    assert sample.question == "q9"
    assert sample.ground_truth is None


def test_item_texts_turn_identifiers_into_passages():
    """도구는 식별자가 아니라 본문을 비교한다."""
    [sample] = build_samples(
        [QuestionOutcome(question_id="q1", returned=())], {"q1": _gold()}, item_texts={"a": "본문"}
    )

    assert sample.ground_truth == ("본문", "b")


def test_the_protocol_is_satisfiable_by_a_hand_written_stub():
    """기본 경로에 구현을 두지 않고도 계약이 실제로 만족될 수 있어야 경계가 의미를 갖는다."""

    class Stub:
        def score(self, samples: Sequence[AnswerSample]) -> Sequence[float | None]:
            return [1.0 if sample.answer else None for sample in samples]

    judge: ExternalJudge = Stub()
    samples = [AnswerSample("q", "a", (), None), AnswerSample("q", None, (), None)]

    assert judge.score(samples) == [1.0, None]
