"""지표 계산의 계약.

이 파일이 고정하는 것은 **숫자가 거짓말하지 않게 하려고 일부러 택한 것들**이다. 평균이 아니라
최소값, 둘 다 빈 짝의 제외, 미판정을 틀림으로 세지 않는 것 — 전부 반대로 하면 점수가 더 좋아
보이고 더 틀린다. 근거는 docs/evaluation-design.md.
"""

from __future__ import annotations

import pytest

from src.core.services.evaluation import collection, indexing, rag, refinement
from src.core.services.evaluation.registry import TOP_K
from src.core.types.evaluation import Direction, MetricSpec

SPEC = MetricSpec(
    name="t.metric",
    pipeline="t",
    direction=Direction.HIGHER_IS_BETTER,
    min_sample_size=1,
    noise_floor=0.0,
    block_relative=0.0,
    block_absolute=1.0,
)


def _source(source: str, **fields: object) -> collection.SourceObservation:
    """관측 하나. 들여다본 항목 수를 따로 말하지 않으면 저장 수와 같다고 본다."""
    fields.setdefault("inspected", fields.get("stored", 0))
    return collection.SourceObservation(source=source, **fields)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 수집
# ---------------------------------------------------------------------------
def test_success_rate_counts_sources_not_items():
    """항목 수로 세면 큰 소스 하나가 나머지 열둘의 고장을 가린다."""
    observations = [
        _source("big", listed=1000, stored=1000),
        _source("broken", listed=10, stored=0),
    ]

    result = collection.source_success_rate(SPEC, observations)

    assert result.value == 0.5
    assert result.sample_size == 2
    assert result.detail["저장_없는_소스"] == ["broken"]


def test_zero_item_sources_are_counted_apart_from_the_success_rate():
    """정상적인 0건과 깨진 선택자는 구별되지 않는다 — 성공률에 녹이면 그 8%가 무엇인지 모른다."""
    observations = [_source("a", listed=0, stored=0), _source("b", listed=5, stored=5)]

    assert collection.zero_item_sources(SPEC, observations).value == 1.0


def test_required_field_fill_reports_the_worst_pair_not_the_average():
    """평균은 좋아진 소스가 나빠진 소스를 가린다. 최소값은 가리지 않는다."""
    observations = [
        _source("good", listed=10, stored=10, required_fields=("title",), filled={"title": 10}),
        _source("bad", listed=10, stored=10, required_fields=("title",), filled={"title": 2}),
    ]

    result = collection.required_field_fill(SPEC, observations)

    assert result.value == pytest.approx(0.2)
    # 표본은 들여다본 항목 수다 — 짝으로 세면 "필드를 많이 선언했다"는 사실만으로 최소 표본이
    # 채워진다.
    assert result.sample_size == 20
    assert result.detail["짝"] == 2
    assert "bad.title" in result.detail["가장_나쁜_짝"]


def test_a_source_that_stored_nothing_is_left_out_of_the_fill_rate():
    """분모가 0인 것을 0으로 세면 수집 실패가 정제 결함으로 보고된다."""
    observations = [
        _source("empty", listed=10, stored=0, required_fields=("title",), filled={}),
        _source("ok", listed=4, stored=4, required_fields=("title",), filled={"title": 4}),
    ]

    result = collection.required_field_fill(SPEC, observations)

    assert result.value == 1.0
    assert result.sample_size == 4
    assert result.detail["짝"] == 1


def test_detail_loss_ignores_sources_that_listed_nothing():
    """0건 소스가 유실률을 0으로 끌어내리면, 수집이 안 되는 상태가 '유실 없음'이 된다."""
    observations = [_source("dead", listed=0, stored=0), _source("live", listed=10, stored=6)]

    result = collection.detail_loss_rate(SPEC, observations)

    assert result.value == pytest.approx(0.4)
    assert result.sample_size == 10


def test_freshness_uses_a_quantile_so_the_slow_tail_shows():
    """평균은 '대체로 빠른데 꼬리가 길다'와 '전반적으로 느리다'를 같은 숫자로 만든다."""
    observations = [
        _source("a", listed=20, stored=20, freshness_lag_hours=[1.0] * 17 + [300.0, 400.0, 500.0])
    ]

    result = collection.freshness_lag_p90(SPEC, observations)

    # 중앙은 꼬리를 보지 못하지만 90분위는 본다. 가장 가까운 순위 방식이라 보간하지 않는다 —
    # 실제로 관측되지 않은 값이 지표로 나가는 것을 막는다.
    assert result.detail["중앙"] == 1.0
    assert result.value == 300.0
    assert result.value in [1.0, 300.0, 400.0, 500.0]


# ---------------------------------------------------------------------------
# 색인
# ---------------------------------------------------------------------------
def test_index_loss_counts_an_overcount_too():
    """색인에만 남은 문서는 마감된 공고를 검색 결과에 올린다."""
    result = indexing.index_loss_rate(SPEC, indexing.IndexObservation(collected=100, indexed=110))

    assert result.value == pytest.approx(0.1)
    assert result.detail["방향"] == "색인이 많다"


def test_index_loss_without_collected_documents_is_not_a_perfect_score():
    """수집이 0건일 때 손실률 0을 내면, 아무것도 없는 상태가 완벽으로 보고된다."""
    result = indexing.index_loss_rate(SPEC, indexing.IndexObservation(collected=0, indexed=0))

    assert result.sample_size == 0


def test_index_lag_is_implemented_but_not_declared_yet():
    """색인 지연은 **계산할 수 있지만 선언하지 않는다.**

    색인 표에 행별 시각 열이 없어서 문서별 지연을 만들 입력이 없다. 선언해 두면 영구히 표본
    0이 되고 덮개가 판정의 일부라서 관문이 영구히 빨갛다 — 늘 빨간 관문은 꺼진다. 구현을 남겨
    두는 이유는 색인에 시각이 생기는 날 선언 한 줄로 켜지게 하는 것이고, 그래서 이 시험이
    그 구현을 살려 둔다.
    """
    from src.core.services.evaluation.registry import INDEXING_METRICS

    assert "indexing.index_lag_p90" not in INDEXING_METRICS

    result = indexing.index_lag_p90(
        SPEC, indexing.IndexObservation(collected=10, indexed=10, lag_minutes=[1.0] * 9 + [90.0])
    )

    assert result.sample_size == 10
    assert result.detail["최대"] == 90.0
    # 입력이 없으면 표본 0으로 끝난다 — 0분을 내놓으면 "지연 없음"으로 보고된다.
    assert indexing.index_lag_p90(SPEC, indexing.IndexObservation(10, 10)).sample_size == 0


# ---------------------------------------------------------------------------
# 정제
# ---------------------------------------------------------------------------
def _judgement(
    field: str, gold: str | None, predicted: str | None, record_id: str = "r1"
) -> refinement.FieldJudgement:
    return refinement.FieldJudgement(
        record_id=record_id, field=field, gold=gold, predicted=predicted
    )


def test_normalization_is_applied_to_both_sides():
    """한쪽에만 적용하면 오차가 부푼다."""
    assert refinement.classify(_judgement("period", "2026-01-01~02", "2026-01-01–02")) is (
        refinement.Outcome.CORRECT
    )
    assert refinement.classify(_judgement("title", " 공모전 ", "공모전")) is (
        refinement.Outcome.CORRECT
    )


def test_an_empty_pair_is_not_counted_as_a_match():
    """둘 다 빈 짝을 맞춤으로 세면, 항상 비우는 쪽이 높은 점수를 받는다."""
    always_empty = [_judgement(f"f{i}", None, None) for i in range(10)]

    result = refinement.field_f1(SPEC, always_empty, lenient=False)

    assert result.value == 0.0
    assert result.sample_size == 0


def test_correct_abstention_is_reported_on_its_own():
    """비워야 할 때 비우는 것은 좋은 성질이지만, 따로 보고될 때만 의미를 갖는다."""
    judgements = [
        _judgement("a", None, None),
        _judgement("b", None, "지어낸 값"),
        _judgement("c", None, None),
        _judgement("d", "있음", "있음"),
    ]

    result = refinement.correct_abstention_rate(SPEC, judgements)

    assert result.value == pytest.approx(2 / 3)
    assert result.sample_size == 3
    assert result.detail["지어낸_짝"] == 1


def test_lenient_gives_partial_credit_where_strict_gives_none():
    """둘의 간격이 진단이다 — 엄격만 낮으면 경계를 잘못 잡은 것이다."""
    judgements = [_judgement("title", "디자인 공모전", "2026 디자인 공모전 안내")]

    strict = refinement.field_f1(SPEC, judgements, lenient=False)
    lenient = refinement.field_f1(SPEC, judgements, lenient=True)

    assert strict.value == 0.0
    assert lenient.value == pytest.approx(0.5)


def test_unrelated_values_do_not_earn_partial_credit():
    """임의의 문자 겹침으로 하면 틀린 추출이 절반 점수를 받는다."""
    assert refinement.classify(_judgement("region", "서울", "부산")) is (
        refinement.Outcome.INCORRECT
    )


def test_record_exact_match_treats_a_correct_blank_as_clean():
    """비워야 할 칸을 비운 레코드를 불일치로 세면, 완전 일치가 영구히 0이 된다."""
    judgements = [
        _judgement("a", "값", "값", record_id="r1"),
        _judgement("b", None, None, record_id="r1"),
        _judgement("a", "값", "다른 값", record_id="r2"),
    ]

    result = refinement.record_exact_match(SPEC, judgements)

    assert result.value == 0.5
    assert result.sample_size == 2


def test_record_exact_match_leaves_out_records_whose_gold_is_all_empty():
    """정답이 전부 빈 레코드를 완전 일치로 세면, 아무것도 못 뽑는 추출기가 만점을 받는다."""
    judgements = [
        _judgement("a", None, None, record_id="r1"),
        _judgement("a", "값", None, record_id="r2"),
    ]

    result = refinement.record_exact_match(SPEC, judgements)

    assert result.value == 0.0
    assert result.sample_size == 1


@pytest.mark.parametrize(("gold", "predicted"), [("서울특별시", "시"), ("100", "0"), ("5", "-5")])
def test_a_tiny_fragment_inside_a_value_is_not_a_partial_match(gold: str, predicted: str):
    """한두 글자가 포함됐다고 부분 일치로 세면, 짧은 조각만 찍어도 점수를 받는다."""
    assert refinement.classify(_judgement("f", gold, predicted)) is refinement.Outcome.INCORRECT


def test_a_genuine_containment_is_still_a_partial_match():
    """짧은 쪽 하한이 지나치면 경계를 잘못 잡은 진짜 부분 일치까지 틀림이 된다."""
    judgement = _judgement("title", "서울특별시 청년수당", "서울특별시")

    assert refinement.classify(judgement) is refinement.Outcome.PARTIAL


def test_brackets_are_part_of_the_value():
    """괄호를 지우면 (주)와 주가 같은 값이 되어 서로 다른 기관이 맞는 것으로 채점된다."""
    assert refinement.classify(_judgement("org", "(주)", "주")) is refinement.Outcome.INCORRECT


def test_the_scorer_version_is_two():
    """규칙을 바꾸고 판을 올리지 않으면 규칙이 다른 두 회차의 점수가 같은 선에 놓인다."""
    assert refinement.SCORER_VERSION == 2


# ---------------------------------------------------------------------------
# RAG
# ---------------------------------------------------------------------------
def _outcome(**fields: object) -> rag.QuestionOutcome:
    return rag.QuestionOutcome(**fields)  # type: ignore[arg-type]


def test_unjudged_items_do_not_count_as_wrong():
    """미판정을 틀림으로 세면 정답집이 자라는 동안 점수가 올라간다 — 품질이 아니라 판정이 늘었다."""
    outcome = _outcome(
        question_id="q1",
        returned=("a", "b", "c"),
        relevant=frozenset({"a"}),
        irrelevant=frozenset({"b"}),
    )

    precision = rag.precision_at_k(SPEC, [outcome], k=3)
    unjudged = rag.unjudged_at_k(SPEC, [outcome], k=3)

    # 판정된 둘(a, b) 중 하나가 O이므로 0.5. 상위 셋을 분모로 쓰면 1/3이 된다.
    assert precision.value == pytest.approx(0.5)
    assert unjudged.value == pytest.approx(1 / 3)


def test_duplicate_identifiers_are_counted_once_in_the_top_k():
    """같은 문서가 여러 번 나온 것을 각각 세면, 한 문서의 판정이 순위표를 채워 점수를 왜곡한다."""
    outcome = _outcome(
        question_id="q1",
        returned=("x", "x", "x", "x", "y"),
        relevant=frozenset({"x"}),
        irrelevant=frozenset({"y"}),
    )

    assert rag.precision_at_k(SPEC, [outcome], k=5).value == pytest.approx(0.5)


def test_duplicate_identifiers_do_not_inflate_unjudged_at_k():
    """중복을 접지 않으면 미판정 문서 하나가 여러 칸으로 세어져 판정 부족이 과장된다."""
    outcome = _outcome(
        question_id="q1",
        returned=("u", "u", "u", "x"),
        relevant=frozenset({"x"}),
    )

    assert rag.unjudged_at_k(SPEC, [outcome], k=4).value == pytest.approx(0.5)


def test_recall_skips_questions_with_nothing_marked():
    """분모가 0인 질문을 만점으로 세면 아직 표시하지 않은 질문이 점수를 부풀린다."""
    outcomes = [
        _outcome(question_id="marked", returned=("a",), relevant=frozenset({"a", "z"})),
        _outcome(question_id="unmarked", returned=("b",)),
    ]

    result = rag.recall_at_k(SPEC, outcomes, k=5)

    assert result.value == 0.5
    assert result.sample_size == 1
    assert result.detail["못_찾은_정답"] == {"marked": ["z"]}


def test_each_question_carries_the_same_weight():
    """항목을 한 덩어리로 세면 정답이 많은 흔한 질문이 좁은 질문을 가린다."""
    outcomes = [
        _outcome(
            question_id="broad",
            returned=tuple(f"b{i}" for i in range(10)),
            relevant=frozenset(f"b{i}" for i in range(10)),
        ),
        _outcome(question_id="narrow", returned=(), relevant=frozenset({"n1"})),
    ]

    result = rag.recall_at_k(SPEC, outcomes, k=10)

    assert result.value == 0.5


def test_an_answer_to_a_question_with_no_answer_is_a_failure():
    """개수를 채우려 드는 쪽은 여기서만 드러난다."""
    outcomes = [
        _outcome(question_id="none1", returned=(), expects_empty=True),
        _outcome(question_id="none2", returned=("something",), expects_empty=True),
    ]

    result = rag.empty_result_correctness(SPEC, outcomes)

    assert result.value == 0.5
    assert result.detail["채워서_돌려준_질문"] == ["none2"]


def test_questions_expecting_nothing_are_left_out_of_recall():
    """빈 결과가 정답인 질문은 재현율의 분모에 들어갈 수 없다."""
    outcomes = [_outcome(question_id="none", returned=(), expects_empty=True)]

    assert rag.recall_at_k(SPEC, outcomes, k=5).sample_size == 0


def test_a_citation_must_be_in_the_source_verbatim():
    """느슨하게 하면 '원문에 비슷한 말이 있다'를 통과시키고, 그것은 인용이 아니다."""
    outcomes = [
        _outcome(
            question_id="q1",
            returned=("a",),
            citations=(
                rag.Citation(
                    quote="지원 자격은 만 34세 이하", source_text="... 지원 자격은 만 34세 이하 ..."
                ),
                rag.Citation(
                    quote="지원 자격은 만 39세 이하", source_text="... 지원 자격은 만 34세 이하 ..."
                ),
            ),
        )
    ]

    result = rag.citation_integrity(SPEC, outcomes)

    assert result.value == 0.5
    assert result.detail["원문에_없는_인용이_나온_질문"] == ["q1"]


def test_line_wrapped_citations_still_match():
    """원문을 복원할 때 줄바꿈이 들어오는데, 그것으로 정합성이 깨지면 안 된다."""
    outcomes = [
        _outcome(
            question_id="q1",
            returned=("a",),
            citations=(
                rag.Citation(quote="만 34세\n이하", source_text="지원 자격은 만 34세 이하다"),
            ),
        )
    ]

    assert rag.citation_integrity(SPEC, outcomes).value == 1.0


def test_top_k_is_declared_in_one_place():
    """평가의 k가 서버가 돌려주는 개수와 어긋나면, 사용자가 보지 않는 순위를 센다."""
    assert TOP_K == 5


# ---------------------------------------------------------------------------
# RAG 단계 관측
# ---------------------------------------------------------------------------
def _stage(name: str, entered: tuple[str, ...], left: tuple[str, ...]) -> rag.StageObservation:
    return rag.StageObservation(name=name, entered=entered, left=left)


def test_a_correct_answer_is_blamed_on_the_stage_that_dropped_it():
    """이 지표의 존재 이유는 단계를 지목하는 것이다 — 값만 나오면 어디를 고칠지 모른다."""
    outcome = _outcome(
        question_id="q",
        returned=("b",),
        relevant=frozenset({"a", "b"}),
        stages=(
            _stage("keyword_retriever", ("a", "b", "c"), ("a", "b", "c")),
            _stage("reranker", ("a", "b", "c"), ("b",)),
        ),
    )

    result = rag.correct_answer_loss(SPEC, [outcome])

    assert result.value == 0.5
    assert result.detail["가장_많이_떨군_단계"] == "reranker"


def test_no_stage_observations_is_unmeasured_not_lossless():
    """관측이 없는 것을 '잃지 않았다'로 읽으면 증거 누락이 가장 좋은 점수를 받는다."""
    outcome = _outcome(question_id="q", returned=("a",), relevant=frozenset({"a"}))

    assert rag.correct_answer_loss(SPEC, [outcome]).sample_size == 0
    assert rag.candidate_attrition(SPEC, [outcome]).sample_size == 0


def test_attrition_is_one_when_nothing_is_lost():
    """1.0이 '줄지 않음'의 기준선이어야 후보가 무너지는 단계가 그 아래로 드러난다."""
    outcome = _outcome(
        question_id="q", returned=("a", "b"), stages=(_stage("reranker", ("a", "b"), ("a", "b")),)
    )

    assert rag.candidate_attrition(SPEC, [outcome]).value == 1.0


def test_attrition_shows_a_collapsing_candidate_set():
    """정답을 잃기 전에 후보 집합이 줄어드는 것이 먼저 보여야 한다."""
    outcome = _outcome(
        question_id="q",
        returned=("a",),
        stages=(_stage("relevance", ("a", "b", "c", "d"), ("a",)),),
    )

    assert rag.candidate_attrition(SPEC, [outcome]).value == 0.25


def test_an_item_dropped_and_re_added_is_not_lost():
    """사용자가 보는 것은 최종 결과다. 중간에 떨어졌다 돌아온 항목을 잃은 것으로 세면 헛된 곳을 가리킨다."""
    outcome = _outcome(
        question_id="q",
        returned=("a",),
        relevant=frozenset({"a"}),
        stages=(
            _stage("relevance", ("a", "b"), ("b",)),
            _stage("reranker", ("b",), ("a", "b")),
        ),
    )

    result = rag.correct_answer_loss(SPEC, [outcome])

    assert result.value == 0.0
    assert result.detail["가장_많이_떨군_단계"] is None


def test_dropped_is_derived_from_entered_and_left():
    """떨군 항목을 따로 저장하면 두 벌이 되어 한쪽만 고쳐진다."""
    stage = _stage("reranker", ("a", "b", "c"), ("b",))

    assert stage.dropped() == frozenset({"a", "c"})


def test_stage_metrics_are_registered_and_the_old_evidence_shape_still_builds():
    """새 필드는 모두 기본값이 있어야 단계 관측이 없는 옛 증거가 깨지지 않는다."""
    from src.core.services.evaluation.registry import RAG_METRICS

    outcome = rag.QuestionOutcome(question_id="q", returned=())

    assert outcome.stages == () and outcome.contexts == () and outcome.answer_text is None
    assert {"rag.correct_answer_loss", "rag.candidate_attrition"} <= set(RAG_METRICS)


def test_one_item_with_many_required_fields_does_not_fake_the_sample():
    """항목 한 건으로 최소 표본을 채우면 관문은 아무것도 보지 않고 초록이 된다."""
    observations = [
        _source(
            "thin",
            listed=1,
            stored=1,
            required_fields=("a", "b", "c", "d", "e"),
            filled={name: 1 for name in "abcde"},
        )
    ]

    result = collection.required_field_fill(SPEC, observations)

    assert result.sample_size == 1
    assert result.detail["짝"] == 5


@pytest.mark.parametrize(
    ("filled", "duplicates"),
    [({"title": 11}, 0), ({}, 11)],
)
def test_an_impossible_observation_is_refused(filled, duplicates):
    """비율이 1을 넘으면 그 값은 "좋다"로 읽히고 임계와 비교되는 순간 아무 뜻도 없다."""
    with pytest.raises(ValueError):
        _source("odd", listed=10, stored=10, filled=filled, duplicates=duplicates)


def test_storing_more_than_listed_is_named_instead_of_hidden():
    """0으로 자르면 세는 법이 틀렸다는 신호가 사라진다."""
    observations = [_source("over", listed=5, stored=9), _source("live", listed=10, stored=6)]

    result = collection.detail_loss_rate(SPEC, observations)

    assert result.detail["목록보다_저장이_많은_소스"] == ["over"]
