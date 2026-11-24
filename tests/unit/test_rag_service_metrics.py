"""서비스 품질 축 지표의 계약.

이 파일이 고정하는 것 둘이다.

- **`unknown`은 결함이 아니다.** 자격을 확인할 수 없는 것은 설계가 요구한 올바른 상태이고,
  그것을 불충족으로 세면 지표가 정직한 안내를 벌해 조합이 아는 척하는 방향으로 밀린다.
- **놓침과 섞임을 함께 잰다.** 하나만 재면 한쪽으로 치우친 조합이 이긴다.
"""

from __future__ import annotations

from src.core.services.evaluation.rag import CardJudgement, FieldCheck, QuestionOutcome
from src.core.services.evaluation.rag_service import (
    card_field_error_rate,
    top_fit_hit_rate,
    top_fit_ratio,
    unavailable_exposure_rate,
    unverified_shown_as_applicable,
)
from src.core.types.evaluation import Direction, MetricSpec

K = 5


def _spec(name: str = "rag.service") -> MetricSpec:
    return MetricSpec(
        name=name,
        pipeline="rag",
        direction=Direction.HIGHER_IS_BETTER,
        min_sample_size=1,
        noise_floor=0.0,
        block_relative=0.0,
        block_absolute=0.1,
    )


def _card(item_id: str, **overrides: object) -> CardJudgement:
    """적합한 카드를 바탕으로 두고 어긋나는 축만 덮어쓴다."""
    base: dict[str, object] = {
        "purpose_match": "match",
        "intake": "open",
        "eligibility": "met",
    }
    base.update(overrides)
    return CardJudgement(item_id=item_id, **base)  # type: ignore[arg-type]


def _question(*cards: CardJudgement, relevant: frozenset[str] | None = None) -> QuestionOutcome:
    return QuestionOutcome(
        question_id="q1",
        returned=tuple(card.item_id for card in cards),
        relevant=relevant if relevant is not None else frozenset({"src:fit"}),
        cards=cards,
    )


def test_a_closed_posting_is_not_fit_even_when_marked_relevant():
    """식별자 지표는 만점인데 사용자에게는 쓸모가 없는 자리 — 이 축이 그 간격을 잡는다."""
    outcome = _question(_card("src:fit", intake="closed"))

    assert top_fit_hit_rate(_spec(), [outcome], k=K).value == 0.0


def test_hit_rate_and_ratio_catch_different_failures():
    """하나라도 찾았는가(놓침)와 그 사이에 무관한 것이 섞였는가(섞임)는 다른 실패다."""
    outcome = _question(
        _card("src:fit"),
        _card("src:wrong", purpose_match="mismatch"),
        _card("src:closed", intake="closed"),
    )

    assert top_fit_hit_rate(_spec(), [outcome], k=K).value == 1.0, "하나는 찾았다"
    assert top_fit_ratio(_spec(), [outcome], k=K).value == 1 / 3, "둘이 섞였다"


def test_the_ratio_detail_carries_the_shown_count():
    """티켓이 `3/5`처럼 실제 표시 건수를 함께 적으라고 요구한다."""
    outcome = _question(_card("src:fit"), _card("src:wrong", purpose_match="mismatch"))

    detail = top_fit_ratio(_spec(), [outcome], k=K).detail

    assert detail["질문별_적합_표시건수"] == {"q1": "1/2"}


def test_questions_without_a_right_answer_are_excluded_from_hit_rate():
    """맞는 공고가 없는 질문에서 아무것도 못 찾는 것은 옳은 동작이다."""
    outcome = _question(_card("src:any"), relevant=frozenset())

    assert top_fit_hit_rate(_spec(), [outcome], k=K).sample_size == 0


def test_closed_and_ineligible_are_counted_separately_in_the_detail():
    """합치면 신선도 문제와 조건 검사 문제가 한 숫자가 되는데, 고칠 곳이 다르다."""
    outcome = _question(
        _card("src:closed", intake="closed"),
        _card("src:unmet", eligibility="unmet"),
        _card("src:fit"),
    )

    value = unavailable_exposure_rate(_spec(), [outcome], k=K)

    assert value.value == 2 / 3
    assert value.detail["마감_노출"] == 1
    assert value.detail["자격_불충족_노출"] == 1


def test_one_card_that_is_both_closed_and_ineligible_is_counted_once():
    """두 번 세면 비율이 1을 넘고, 1을 넘는 비율은 지표가 깨진 것으로 읽힌다."""
    outcome = _question(_card("src:bad", intake="closed", eligibility="unmet"))

    assert unavailable_exposure_rate(_spec(), [outcome], k=K).value == 1.0


def test_unknown_eligibility_is_not_counted_as_unavailable():
    """확인할 수 없는 것은 잘못이 아니다 — 벌하면 모르는 것을 아는 척하게 된다."""
    outcome = _question(_card("src:maybe", eligibility="unknown"))

    assert unavailable_exposure_rate(_spec(), [outcome], k=K).value == 0.0


def test_asserting_applicability_on_unknown_eligibility_is_the_failure():
    """이 서비스의 계약은 '자격 미상을 충족으로 바꾸지 않는다'다."""
    honest = _card("src:honest", eligibility="unknown", displayed_as_applicable=False)
    asserted = _card("src:asserted", eligibility="unknown", displayed_as_applicable=True)
    outcome = _question(honest, asserted)

    value = unverified_shown_as_applicable(_spec(), [outcome], k=K)

    assert value.sample_size == 2, "분모는 자격이 미상인 표시 카드다"
    assert value.value == 0.5
    assert value.detail["단정한_공고"] == ["src:asserted"]


def test_a_confirmed_card_shown_as_applicable_is_not_in_the_denominator():
    """자격이 확인된 카드를 신청 가능으로 표시하는 것은 옳은 동작이다."""
    outcome = _question(_card("src:fit", displayed_as_applicable=True))

    assert unverified_shown_as_applicable(_spec(), [outcome], k=K).sample_size == 0


def test_field_errors_are_counted_per_field_and_named():
    """검색은 맞았는데 표시가 틀린 자리 — 다른 어느 지표에도 나타나지 않는다."""
    card = CardJudgement(
        item_id="src:fit",
        purpose_match="match",
        intake="open",
        eligibility="met",
        field_checks=(
            FieldCheck(field="마감일", matches_source=False),
            FieldCheck(field="지원혜택", matches_source=True),
            FieldCheck(field="공고링크", matches_source=True),
        ),
    )
    outcome = _question(card)

    value = card_field_error_rate(_spec(), [outcome], k=K)

    assert value.sample_size == 3, "표본은 확인한 칸 수다"
    assert value.value == 1 / 3
    assert value.detail["칸별_오류_수"] == {"마감일": 1}


def test_duplicate_cards_for_one_posting_are_folded():
    """사용자가 보는 것도 공고당 카드 하나다 — 접지 않으면 자리를 둘 차지한다."""
    outcome = _question(_card("src:fit"), _card("src:fit", purpose_match="mismatch"))

    assert top_fit_ratio(_spec(), [outcome], k=K).detail["질문별_적합_표시건수"] == {"q1": "1/1"}
