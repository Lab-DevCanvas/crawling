"""검색 경로가 적는 단계별 관측의 계약.

고정하는 것은 셋이다 — 적힌 단계 이름이 **선언된 순서의 부분열**인가, 떨군 후보가 그것을 떨군
단계에 붙는가, 그리고 **적는 일이 실패해도 검색이 성공하는가**. 세 번째가 없으면 평가를 위해
둔 장치가 사용자의 검색을 깨뜨린다. 근거는 docs/evaluation-platform.md 4절.
"""

from __future__ import annotations

import asyncio

import pytest

from src.api.services.ai_search_service import AISearchService, SearchAdmission
from src.core.services.evaluation import rag
from src.core.services.evaluation.stage_capture import (
    StageCollector,
    StageOrderError,
    order_problem,
    stage_from_payload,
    stage_payload,
)
from src.core.services.search_policy import document_version
from src.core.types.ai_search import (
    Evidence,
    GeneratedAnswer,
    GroundedClaim,
    Recommendation,
    RelevanceSelection,
    RelevantCandidate,
    SearchCandidate,
    SearchCommand,
    SearchIntent,
)
from src.core.types.evaluation import MetricSpec
from src.shared.config.variants import (
    OBSERVED_STAGE_ORDER,
    PROVIDER_OBSERVED_STAGES,
    STAGE_NAMES,
)


def _candidate(detail_id: str) -> SearchCandidate:
    document = {
        "title": "데이터 분석 공모전",
        "source": "campuspick",
        "source_native_id": detail_id,
        "category": "contest",
        "period_status": "ongoing",
        "period_end": "2099-10-31",
        "regions": ["SEOUL"],
        "benefits": [{"amount": "100만원", "amount_krw": 1000000}],
    }
    return SearchCandidate(
        detail_id,
        document,
        document_version(document),
        [Evidence(f"{detail_id}:e", detail_id, None, "데이터 분석", "v1", "")],
    )


class _Backend:
    """질의 해석·키워드 검색·생성을 한 몸으로 맡는 가짜. 떨구는 자리는 시험이 고른다."""

    def __init__(self, detail_ids: tuple[str, ...] = ("a", "b", "c")):
        self.intent = SearchIntent("데이터", ["데이터"], "recommend")
        self.candidates = [_candidate(detail_id) for detail_id in detail_ids]
        #: 원장 재적재에서 사라지는 식별자 — `freshness` 단계가 떨군다.
        self.vanished: set[str] = set()

    async def interpret(self, command, as_of):
        return self.intent

    async def within(self, intent):
        return None

    async def retrieve(self, intent, limit):
        return list(self.candidates)

    async def reload(self, ids):
        return [
            candidate
            for candidate in self.candidates
            if candidate.detail_id in ids and candidate.detail_id not in self.vanished
        ]

    async def generate(self, command, intent, candidates, as_of):
        return GeneratedAnswer(
            [GroundedClaim("데이터 활동입니다.", [candidates[0].evidence[0].evidence_id])],
            [
                Recommendation(c.detail_id, "데이터 경험", [c.evidence[0].evidence_id])
                for c in candidates
            ],
        )


class _Relevance:
    """관련성 심판. 넘긴 식별자만 통과시킨다."""

    def __init__(self, keep: set[str]):
        self.keep = keep

    async def select_relevant(self, command, intent, pool):
        return RelevanceSelection(
            [
                RelevantCandidate(
                    c.detail_id, [c.evidence[0].evidence_id], "관련 있다", "데이터 분석"
                )
                for c in pool
                if c.detail_id in self.keep
            ]
        )


class _Exploding:
    def __init__(self) -> None:
        self.calls = 0

    def observe(self, **_: object) -> None:
        self.calls += 1
        raise RuntimeError("관측 저장소가 흔들린다")


def _service(backend: _Backend, recorder: object | None, **kwargs) -> AISearchService:
    return AISearchService(
        backend,
        backend,
        backend,
        SearchAdmission(10, 100, 2),
        enabled=True,
        stage_recorder=recorder,  # type: ignore[arg-type]
        **kwargs,
    )


def _run(service: AISearchService, message: str = "데이터 활동 찾아줘", **kwargs):
    return asyncio.run(service.search(SearchCommand(message, **kwargs)))


def _only_request(collector: StageCollector) -> tuple[rag.StageObservation, ...]:
    assert len(collector.requests()) == 1
    return collector.stages(collector.requests()[0])


# --- 선언 ---


def test_the_declared_order_has_no_repeats():
    """같은 이름이 두 번 있으면 부분열 검사가 뒤집힌 순서를 통과시킨다."""
    assert len(OBSERVED_STAGE_ORDER) == len(set(OBSERVED_STAGE_ORDER))


def test_observed_provider_stages_use_the_variant_declaration_names():
    """공급자가 있는 관측 단계는 변형 선언과 **같은 이름**이어야 한다.

    한쪽에서 이름을 바꾸면 증거의 단계 이름과 조합 선언의 단계 이름이 조용히 갈리고, 그러면
    "어느 단계가 떨궜나"가 가리키는 이름이 선언에 없는 이름이 된다.
    """
    # **상등으로 본다.** 부분집합만 보면 이 집합을 비워 둬도 통과하고, 그러면 "공급자가 있는
    # 관측 단계"라는 정의가 코드에서 사라진 채 이름만 남는다 — 공급자 단계가 하나 늘어도
    # 아무것도 실패하지 않는다.
    assert PROVIDER_OBSERVED_STAGES == STAGE_NAMES & set(OBSERVED_STAGE_ORDER)


# --- 담는 쪽 ---


def test_an_unknown_stage_name_is_refused_when_the_evidence_is_taken_out():
    """적는 쪽에서 거절하면 검색이 깨진다 — 증거를 꺼낼 때 거절한다."""
    collector = StageCollector()
    collector.observe(request_id="r", name="없는단계", entered=(), left=(), elapsed_ms=None)

    with pytest.raises(StageOrderError):
        collector.stages("r")


def test_an_inverted_order_is_refused():
    collector = StageCollector()
    collector.observe(request_id="r", name="limit", entered=(), left=(), elapsed_ms=None)
    collector.observe(request_id="r", name="filter", entered=(), left=(), elapsed_ms=None)

    with pytest.raises(StageOrderError):
        collector.stages("r")


def test_stages_that_did_not_run_are_fine():
    """조합에 공급자가 없으면 그 단계는 빠진다 — 빠진 것은 틀린 것이 아니다."""
    assert order_problem(["retrieval", "limit"]) is None


def test_requests_are_kept_apart():
    collector = StageCollector()
    collector.observe(request_id="r1", name="filter", entered=("a",), left=(), elapsed_ms=None)
    collector.observe(request_id="r2", name="filter", entered=("b",), left=("b",), elapsed_ms=None)

    assert collector.stages("r1")[0].dropped() == {"a"}
    assert collector.stages("r2")[0].dropped() == frozenset()
    assert set(collector.requests()) == {"r1", "r2"}


def test_the_evidence_block_survives_a_round_trip():
    observation = rag.StageObservation(
        name="filter", entered=("a", "b"), left=("a",), elapsed_ms=12.5
    )

    assert stage_from_payload(stage_payload(observation)) == observation


def test_a_missing_elapsed_stays_unknown():
    """0으로 채우면 "빨랐다"로 읽힌다."""
    assert stage_from_payload({"name": "filter"}).elapsed_ms is None


# --- 검색 경로 ---


def test_the_search_path_records_the_declared_subsequence():
    collector = StageCollector()
    _run(_service(_Backend(), collector))

    assert [observation.name for observation in _only_request(collector)] == [
        "retrieval",
        "freshness",
        "filter",
        "duplicates",
        "limit",
        "recheck",
    ]


def test_the_relevance_stage_is_recorded_where_it_runs():
    collector = StageCollector()
    _run(_service(_Backend(), collector, relevance=_Relevance({"a", "b", "c"})))

    names = [observation.name for observation in _only_request(collector)]
    assert names.index("duplicates") < names.index("relevance") < names.index("limit")


def test_a_dropped_candidate_is_charged_to_the_stage_that_dropped_it():
    """단계 지표의 쓸모는 값이 아니라 **범인의 이름**이다."""
    collector = StageCollector()
    _run(_service(_Backend(), collector, relevance=_Relevance({"a"})))

    dropped = {
        observation.name: observation.dropped()
        for observation in _only_request(collector)
        if observation.dropped()
    }
    assert dropped == {"relevance": frozenset({"b", "c"})}


def test_a_candidate_that_left_the_ledger_is_charged_to_the_recheck_stage():
    backend = _Backend()
    collector = StageCollector()
    backend.vanished = {"c"}

    _run(_service(backend, collector))

    dropped = {
        observation.name: observation.dropped()
        for observation in _only_request(collector)
        if observation.dropped()
    }
    assert dropped == {"freshness": frozenset({"c"})}


def test_the_first_stage_is_a_starting_point():
    """출발점에서는 들어온 것과 나간 것이 같다 — 못 찾은 정답은 재현율이 말한다."""
    collector = StageCollector()
    _run(_service(_Backend(), collector))

    retrieval = _only_request(collector)[0]
    assert retrieval.name == "retrieval"
    assert retrieval.entered == retrieval.left


def test_previously_returned_items_enter_the_first_stage_as_requested():
    """이전 결과를 다시 쓰는 질문에서는 **요청한 식별자**가 들어오고 원장에 남은 것이 나간다."""
    backend = _Backend()
    backend.intent = SearchIntent("데이터", ["데이터"], "recommend", use_previous_results=True)
    backend.vanished = {"b"}
    collector = StageCollector()

    _run(_service(backend, collector), previous_result_ids=["a", "b"])

    retrieval = _only_request(collector)[0]
    assert retrieval.entered == ("a", "b")
    assert retrieval.left == ("a",)


def test_elapsed_time_is_measured():
    collector = StageCollector()
    _run(_service(_Backend(), collector))

    assert all(
        observation.elapsed_ms is not None and observation.elapsed_ms >= 0
        for observation in _only_request(collector)
    )


def test_a_failing_recorder_does_not_break_the_search():
    """평가를 위해 둔 장치가 사용자의 검색을 깨뜨리면 쓸모와 대가가 맞지 않는다."""
    exploding = _Exploding()

    result = _run(_service(_Backend(), exploding))

    assert result.status == "ok"
    assert exploding.calls >= 2


def test_without_a_recorder_nothing_is_built():
    """관측을 쓰지 않는 운영 경로에서 식별자 목록을 만들지 않는다."""
    service = _service(_Backend(), None)

    assert service._marks([_candidate("a")]) == ()
    assert _run(service).status == "ok"


# --- 지표와 맞물리는 자리 ---


def _spec() -> MetricSpec:
    return MetricSpec(
        name="rag.correct_answer_loss",
        pipeline="rag",
        direction="lower_is_better",
        min_sample_size=1,
        noise_floor=0.0,
        block_relative=0.0,
        block_absolute=1.0,
    )


def test_the_metric_names_the_stage_that_lost_the_answer():
    """관측이 실제로 지표를 먹인다 — 모양만 맞고 값이 나오지 않는 상태를 막는다."""
    collector = StageCollector()
    backend = _Backend()
    result = _run(_service(backend, collector, relevance=_Relevance({"a"})))

    outcome = rag.QuestionOutcome(
        question_id="q1",
        returned=tuple(card.detail_id for card in result.results),
        relevant=frozenset({"a", "b"}),
        stages=collector.stages(result.request_id),
    )
    value = rag.correct_answer_loss(_spec(), [outcome])

    assert value.value == pytest.approx(0.5)
    assert value.detail["가장_많이_떨군_단계"] == "relevance"
