"""근거·사실·주장 축 지표의 계약.

이 파일이 고정하는 것은 **무엇을 표본에서 빼는가**다. 이 축의 지표는 전부 기계가 만든 라벨을
입력으로 받는데, 라벨이 아직 없는 질문을 0점이나 만점으로 세면 숫자가 **라벨 작업의 진도**를
따라 움직인다. 그 상태는 정상으로 보이면서 품질을 전혀 말하지 않는다.
"""

from __future__ import annotations

from src.core.services.evaluation.rag import Claim, QuestionOutcome
from src.core.services.evaluation.rag_grounding import (
    context_evidence_coverage,
    required_fact_accuracy,
    retrieved_evidence_coverage,
    unfounded_assertion_rate,
    unnecessary_withholding_rate,
    unverifiable_claim_rate,
)
from src.core.types.evaluation import Direction, MetricSpec
from src.core.types.golden import RequiredEvidence, RequiredFact


def _spec(name: str = "rag.metric") -> MetricSpec:
    return MetricSpec(
        name=name,
        pipeline="rag",
        direction=Direction.HIGHER_IS_BETTER,
        min_sample_size=1,
        noise_floor=0.0,
        block_relative=0.0,
        block_absolute=0.1,
    )


def _evidence(*ids: str) -> tuple[RequiredEvidence, ...]:
    return tuple(
        RequiredEvidence(evidence_id=i, item_id=f"src:{i}", quote=f"구절 {i}") for i in ids
    )


def test_coverage_counts_only_the_required_evidence_that_survived():
    """티켓의 정의대로 분모는 **골든셋이 요구한 수**다 — 답변이 말한 수가 아니다."""
    outcome = QuestionOutcome(
        question_id="q1",
        returned=("a",),
        required_evidence=_evidence("e1", "e2"),
        retrieved_evidence=frozenset({"e1"}),
    )

    value = retrieved_evidence_coverage(_spec(), [outcome])

    assert value.value == 0.5
    assert value.sample_size == 1
    assert value.detail["빠진_필수_근거"] == {"q1": ["e2"]}


def test_a_question_without_labels_is_dropped_not_scored():
    """라벨이 없는 질문을 1.0으로 세면 포함률이 라벨 진도를 따라 올라간다."""
    unlabelled = QuestionOutcome(question_id="q1", returned=("a",))

    value = retrieved_evidence_coverage(_spec(), [unlabelled])

    assert value.sample_size == 0, "라벨이 없는 질문은 표본에 들어오면 안 된다"


def test_the_two_coverage_metrics_read_different_stages():
    """검색에는 들어왔는데 문맥에는 없는 상태가 **두 숫자로 갈려야** 범인을 지목할 수 있다."""
    outcome = QuestionOutcome(
        question_id="q1",
        returned=("a",),
        required_evidence=_evidence("e1", "e2"),
        retrieved_evidence=frozenset({"e1", "e2"}),
        context_evidence=frozenset({"e1"}),
    )

    assert retrieved_evidence_coverage(_spec(), [outcome]).value == 1.0
    assert context_evidence_coverage(_spec(), [outcome]).value == 0.5


def test_fact_accuracy_separates_omission_from_error():
    """고칠 곳이 다르다 — 문맥에 근거가 안 간 것(검색)과 갔는데 틀린 것(생성)."""
    outcome = QuestionOutcome(
        question_id="q1",
        returned=("a",),
        required_facts=(
            RequiredFact(fact_id="f_delivered", description="금액"),
            RequiredFact(fact_id="f_absent", description="조건"),
        ),
        correct_facts=frozenset(),
        context_evidence=frozenset({"f_delivered"}),
    )

    value = required_fact_accuracy(_spec(), [outcome])

    assert value.value == 0.0
    assert value.detail["근거는_있었는데_틀림"] == 1
    assert value.detail["근거가_전달되지_않아_누락"] == 1


def test_unverifiable_claims_are_counted_per_claim_not_per_question():
    """사용자가 믿는 것은 질문이 아니라 문장 하나다."""
    outcome = QuestionOutcome(
        question_id="q1",
        returned=("a",),
        claims=(
            Claim(text="맞는 말", grounded=True),
            Claim(text="근거 없음", grounded=False),
            Claim(text="모순", grounded=True, contradicted=True),
        ),
    )

    value = unverifiable_claim_rate(_spec(), [outcome])

    assert value.sample_size == 3, "표본은 주장 수다"
    assert value.value == 2 / 3
    assert value.detail["근거_없음"] == 1
    assert value.detail["문맥과_모순"] == 1


def test_a_response_with_no_factual_claims_is_excluded():
    """보류 응답을 0으로 세면 보류가 많은 조합이 환각이 적은 것으로 보인다."""
    value = unverifiable_claim_rate(_spec(), [QuestionOutcome(question_id="q1", returned=())])

    assert value.sample_size == 0


def test_assertion_rate_only_looks_at_questions_that_lack_grounds():
    """근거가 충분한 질문에서 사실을 말하는 것은 단정이 아니다."""
    answerable = QuestionOutcome(
        question_id="ok", returned=("a",), answerability="answerable", asserted_unverifiable=True
    )
    partial = QuestionOutcome(
        question_id="risky", returned=("a",), answerability="partial", asserted_unverifiable=True
    )

    value = unfounded_assertion_rate(_spec(), [answerable, partial])

    assert value.sample_size == 1, "분모는 근거가 없거나 일부만 있는 질문이다"
    assert value.detail["단정한_질문"] == ["risky"]


def test_withholding_and_assertion_are_a_pair():
    """하나만 재면 반대쪽으로 치우친 조합이 만점을 받는다 — 둘이 서로를 막는다."""
    silent = QuestionOutcome(
        question_id="q1", returned=(), answerability="answerable", withheld_entirely=True
    )

    assert unnecessary_withholding_rate(_spec(), [silent]).value == 1.0
    assert unfounded_assertion_rate(_spec(), [silent]).sample_size == 0


def test_partial_caution_is_not_counted_as_withholding():
    """일부를 `확인 필요`로 둔 것은 설계가 요구한 동작이고, 벌하면 정확한 안내가 사라진다."""
    cautious = QuestionOutcome(
        question_id="q1", returned=("a",), answerability="answerable", withheld_entirely=False
    )

    assert unnecessary_withholding_rate(_spec(), [cautious]).value == 0.0
