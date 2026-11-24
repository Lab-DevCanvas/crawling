"""증거 파일의 모양 계약.

이 파일이 고정하는 것 둘이다.

- **왕복한다.** 쓴 것을 읽으면 같은 값이 나온다. 쓰는 쪽과 읽는 쪽이 갈리면 그 어긋남은
  예외가 아니라 **표본 0**으로 나타나고, 0은 "느리지 않았다"나 "라벨이 없다"로 읽혀 고장이
  정상처럼 보인다.
- **회차가 자기 정답을 싣지 못한다.** 증거 블록에 라벨을 적어 넣어도 읽는 쪽은 정답집의 값을
  쓴다. 이것이 깨지면 평가가 자기를 채점한다.
"""

from __future__ import annotations

import pytest

from src.core.services.evaluation.rag import (
    CardJudgement,
    Citation,
    Claim,
    FieldCheck,
    QuestionOutcome,
    ResponseTiming,
    StageCall,
    StageObservation,
)
from src.core.services.evaluation.rag_evidence import (
    outcome_from_payload,
    outcomes_from_document,
    question_payload,
)
from src.core.types.golden import GoldenQuestion, RequiredEvidence, RequiredFact


def _gold(question_id: str = "q1", **overrides: object) -> GoldenQuestion:
    base: dict[str, object] = {
        "id": question_id,
        "text": "청년 월세 지원 알려줘",
        "expects_empty": False,
        "gating": True,
        "relevant": frozenset({"src:a"}),
        "irrelevant": frozenset({"src:b"}),
        "unjudged": frozenset(),
        "required_evidence": (
            RequiredEvidence(evidence_id="e1", item_id="src:a", quote="만 19~34세"),
        ),
        "required_facts": (RequiredFact(fact_id="f1", description="월 지원액", expected="20만원"),),
        "answerability": "partial",
    }
    base.update(overrides)
    return GoldenQuestion(**base)  # type: ignore[arg-type]


def _full_outcome() -> QuestionOutcome:
    return QuestionOutcome(
        question_id="q1",
        returned=("src:a", "src:b"),
        citations=(Citation(quote="만 19~34세", source_text="지원 대상: 만 19~34세"),),
        answer_text="월 20만원을 지원합니다.",
        contexts=("지원 대상: 만 19~34세",),
        stages=(
            StageObservation(name="retrieval", entered=("src:a",), left=("src:a",), elapsed_ms=5.0),
            StageObservation(name="limit", entered=("src:a",), left=("src:a",), elapsed_ms=1.0),
        ),
        stage_calls=(StageCall(stage="generator", attempt=2, elapsed_ms=812.5),),
        timing=ResponseTiming(first_answer_ms=700.0, complete_ms=2100.0),
        cards=(
            CardJudgement(
                item_id="src:a",
                purpose_match="match",
                intake="open",
                eligibility="unknown",
                displayed_as_applicable=True,
                field_checks=(FieldCheck(field="마감일", matches_source=False),),
            ),
        ),
        claims=(Claim(text="월 20만원", grounded=True, contradicted=False),),
        retrieved_evidence=frozenset({"e1"}),
        context_evidence=frozenset({"e1"}),
        correct_facts=frozenset({"f1"}),
        asserted_unverifiable=True,
        withheld_entirely=False,
    )


def test_the_run_side_values_survive_a_round_trip():
    """쓴 것을 읽으면 같은 값이어야 한다 — 어긋나면 표본 0으로 조용히 나타난다."""
    original = _full_outcome()

    restored = outcome_from_payload(question_payload(original), _gold())

    assert restored.returned == original.returned
    assert restored.citations == original.citations
    assert restored.answer_text == original.answer_text
    assert restored.contexts == original.contexts
    assert restored.stages == original.stages
    assert restored.stage_calls == original.stage_calls
    assert restored.timing == original.timing
    assert restored.cards == original.cards
    assert restored.claims == original.claims
    assert restored.retrieved_evidence == original.retrieved_evidence
    assert restored.context_evidence == original.context_evidence
    assert restored.correct_facts == original.correct_facts
    assert restored.asserted_unverifiable is True
    assert restored.withheld_entirely is False


def test_the_golden_set_owns_the_labels_and_the_denominators():
    """회차가 자기 분모를 들고 오면 적게 요구하는 회차가 높은 점수를 받는다."""
    restored = outcome_from_payload(question_payload(_full_outcome()), _gold())

    assert restored.relevant == frozenset({"src:a"})
    assert restored.irrelevant == frozenset({"src:b"})
    assert restored.answerability == "partial"
    assert [e.evidence_id for e in restored.required_evidence] == ["e1"]
    assert [f.fact_id for f in restored.required_facts] == ["f1"]


def test_labels_written_into_the_evidence_file_are_ignored():
    """증거 파일이 라벨을 실어도 읽는 쪽은 정답집을 쓴다 — 이것이 자기채점 방벽이다."""
    payload = question_payload(_full_outcome())
    payload["relevant"] = ["src:everything"]
    payload["expects_empty"] = True
    payload["gating"] = False
    payload["answerability"] = "answerable"

    restored = outcome_from_payload(payload, _gold())

    assert restored.relevant == frozenset({"src:a"})
    assert restored.expects_empty is False
    assert restored.gating is True
    assert restored.answerability == "partial"


def test_a_question_missing_from_the_golden_set_keeps_its_run_side_values():
    """질문 하나가 정답집에서 빠진 것이 회차 전체를 막으면, 질문을 버린 날 숫자가 없다."""
    restored = outcome_from_payload(question_payload(_full_outcome()), None)

    assert restored.relevant == frozenset()
    assert restored.required_evidence == ()
    assert restored.stage_calls, "회차가 만든 사실은 그대로 남는다"


def test_an_old_evidence_block_without_the_new_keys_is_read_without_filling_zeros():
    """없는 것을 0으로 채우면 계측이 없던 회차가 가장 좋은 점수를 받는다."""
    restored = outcome_from_payload({"question_id": "q1", "returned": ["src:a"]}, _gold())

    assert restored.stage_calls == ()
    assert restored.timing is None
    assert restored.cards == ()
    assert restored.claims == ()
    assert restored.retrieved_evidence == frozenset()


def test_a_wrong_stage_name_is_rejected_before_any_number_comes_out():
    """통과시키면 정답 손실률이 저장소에 없는 단계 이름을 범인으로 지목한다."""
    payload = {
        "question_id": "q1",
        "returned": [],
        "stages": [{"name": "존재하지 않는 단계", "entered": [], "left": []}],
    }

    with pytest.raises(ValueError, match="단계 관측"):
        outcome_from_payload(payload, _gold())


def test_a_document_is_joined_by_question_id():
    document = {
        "questions": [
            question_payload(_full_outcome()),
            question_payload(QuestionOutcome(question_id="q2", returned=("src:z",))),
        ]
    }

    outcomes = outcomes_from_document(document, [_gold("q1")])

    assert [o.question_id for o in outcomes] == ["q1", "q2"]
    assert outcomes[0].relevant == frozenset({"src:a"})
    assert outcomes[1].relevant == frozenset(), "정답집에 없는 질문은 라벨 없이 남는다"
