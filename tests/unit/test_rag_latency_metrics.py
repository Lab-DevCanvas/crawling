"""시간 축 지표의 계약.

이 파일이 고정하는 것은 **재지 못한 것이 "빠르다"로 읽히지 않는다**는 것이다. 검색 경로가
시간을 내보내지 않으면 표본이 0이어야 하고, 0을 값으로 채우면 가장 흔한 실패(증거 누락)가
가장 좋은 점수를 받는다.
"""

from __future__ import annotations

from src.core.services.evaluation.rag import QuestionOutcome, ResponseTiming, StageCall
from src.core.services.evaluation.rag_latency import (
    complete_latency_p95,
    first_answer_latency_p95,
    stage_llm_latency_p95,
)
from src.core.types.evaluation import Direction, MetricSpec


def _spec(name: str = "rag.latency") -> MetricSpec:
    return MetricSpec(
        name=name,
        pipeline="rag",
        direction=Direction.LOWER_IS_BETTER,
        min_sample_size=1,
        noise_floor=0.0,
        block_relative=0.0,
        block_absolute=100.0,
    )


def test_no_timings_means_zero_samples_not_zero_milliseconds():
    """표본 0과 값 0은 다르다 — 섞이면 계측이 빠진 회차가 가장 빠른 회차가 된다."""
    bare = QuestionOutcome(question_id="q1", returned=("a",))

    for metric in (stage_llm_latency_p95, first_answer_latency_p95, complete_latency_p95):
        value = metric(_spec(), [bare])
        assert value.sample_size == 0, f"{metric.__name__}가 없는 시각을 표본으로 셌다"


def test_the_value_is_the_slowest_stage_not_the_sum():
    """합계는 한 단계가 두 배 느려진 것을 희석하고, 조합마다 단계 수가 달라 견줄 수 없다."""
    outcome = QuestionOutcome(
        question_id="q1",
        returned=("a",),
        stage_calls=(
            StageCall(stage="query_interpreter", attempt=1, elapsed_ms=100.0),
            StageCall(stage="generator", attempt=1, elapsed_ms=900.0),
        ),
    )

    value = stage_llm_latency_p95(_spec(), [outcome])

    assert value.value == 900.0
    assert value.detail["가장_느린_단계"] == "generator"
    assert value.detail["단계별"]["query_interpreter"] == {"p50": 100.0, "p95": 100.0}


def test_samples_are_calls_so_retries_are_visible():
    """재시도도 한 번의 기다림이다 — 질문으로 세면 그 기다림이 사라진다."""
    outcome = QuestionOutcome(
        question_id="q1",
        returned=("a",),
        stage_calls=(
            StageCall(stage="generator", attempt=1, elapsed_ms=200.0),
            StageCall(stage="generator", attempt=2, elapsed_ms=400.0),
        ),
    )

    value = stage_llm_latency_p95(_spec(), [outcome])

    assert value.sample_size == 2
    assert value.detail["재시도_호출"] == 1


def test_percentile_returns_an_observed_value():
    """보간한 값은 실제로 일어난 적이 없는 시간이고, 표본이 적을 때 꼬리를 과소평가한다."""
    outcomes = [
        QuestionOutcome(
            question_id=f"q{i}",
            returned=("a",),
            stage_calls=(StageCall(stage="generator", attempt=1, elapsed_ms=float(ms)),),
        )
        for i, ms in enumerate((100, 200, 300, 400, 5000))
    ]

    value = stage_llm_latency_p95(_spec(), outcomes)

    assert value.value == 5000.0, "P95는 실측 중 하나여야 한다"


def test_first_answer_and_complete_are_read_from_their_own_slots():
    """둘을 한 칸으로 합치면 '첫 글자가 떴다'와 '다 떴다'가 구별되지 않는다."""
    outcome = QuestionOutcome(
        question_id="q1",
        returned=("a",),
        timing=ResponseTiming(first_answer_ms=800.0, complete_ms=2500.0),
    )

    assert first_answer_latency_p95(_spec(), [outcome]).value == 800.0
    assert complete_latency_p95(_spec(), [outcome]).value == 2500.0


def test_the_server_side_caveat_travels_with_the_number():
    """이 숫자가 UI 체감으로 읽히면 늘 낙관적인 값이 사용자 경험으로 보고된다."""
    outcome = QuestionOutcome(
        question_id="q1", returned=("a",), timing=ResponseTiming(first_answer_ms=10.0)
    )

    detail = first_answer_latency_p95(_spec(), [outcome]).detail

    assert "주의" in detail
    assert "렌더링" in str(detail["주의"])


def test_a_half_measured_timing_contributes_only_what_it_has():
    """첫 답변만 재고 완료를 못 쟀으면, 완료 지표의 표본에 들어오지 않아야 한다."""
    outcome = QuestionOutcome(
        question_id="q1",
        returned=("a",),
        timing=ResponseTiming(first_answer_ms=800.0, complete_ms=None),
    )

    assert first_answer_latency_p95(_spec(), [outcome]).sample_size == 1
    assert complete_latency_p95(_spec(), [outcome]).sample_size == 0
