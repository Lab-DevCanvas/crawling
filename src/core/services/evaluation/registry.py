"""
지표 이름을 **재는 함수**에 묶는 유일한 지점.

역할/범위: 선언 파일의 이름과 구현을 짝짓는다. 임계는 선언이 갖고, 계산은 각 지표 모듈이
가지며, 여기 있는 것은 그 둘 사이의 대응뿐이다.

## 왜 손으로 적는가 — 자동 발견을 쓰지 않는다

모듈을 훑어 함수를 모으면 이름을 적을 일이 없어 편하다. 그런데 그러면 **이름이 함수 이름에
묶이고**, 함수를 옮기거나 이름을 바꿀 때 선언 파일과 조용히 어긋난다. 이 저장소는 그 반대쪽
답을 이미 갖고 있다 — 이름을 적는 자리를 하나로 두고, 거기 없는 이름은 거절한다. 그 거절이
없으면 오타 하나가 "그 지표는 돌지 않았다"가 되고, 돌지 않은 지표는 **나빠지지 않은 것처럼**
보인다.

## 증거는 파이프라인마다 다르다

지표를 재는 데 필요한 것이 파이프라인마다 다르다 — 수집은 소스별 관측 수열이고, 색인은 숫자
둘이고, RAG는 질문별 결과다. 그 넷을 하나의 모양으로 억지로 맞추지 않는다. 대신 **파이프라인별로
묶음**을 두고, 배치 진입점이 그 파이프라인에 맞는 증거를 넘긴다. 다섯 번째가 생기면 묶음 하나와
선언 블록 하나를 더한다.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Final

from src.core.services.evaluation import (
    collection,
    indexing,
    rag,
    rag_grounding,
    rag_latency,
    rag_service,
    refinement,
)
from src.core.types.evaluation import MetricSpec, MetricValue

#: 수집 지표: 소스별 관측 수열을 받는다.
CollectionMetric = Callable[[MetricSpec, Sequence[collection.SourceObservation]], MetricValue]
#: 색인 지표: 회차 관측 하나를 받는다.
IndexingMetric = Callable[[MetricSpec, indexing.IndexObservation], MetricValue]
#: 정제 지표: 필드 판정 수열을 받는다.
RefinementMetric = Callable[[MetricSpec, Sequence[refinement.FieldJudgement]], MetricValue]
#: RAG 지표: 질문별 결과 수열을 받는다. `k`가 필요한 지표는 아래에서 묶어 둔다.
RagMetric = Callable[[MetricSpec, Sequence[rag.QuestionOutcome]], MetricValue]

#: 상위 몇 개를 보는가. 서버가 돌려주는 개수와 같아야 한다 — 다르면 평가가 사용자가 보지 않는
#: 순위까지 세거나, 사용자가 보는 것을 놓친다.
TOP_K: Final = 5


def _at_k(metric: Callable[..., MetricValue]) -> RagMetric:
    """`k`를 받는 지표를 `k` 없는 모양으로 묶고, 관문용/지표판 전용 분리를 씌운다.

    `k`의 단일 출처는 `TOP_K`다. 분리를 여기서 씌우는 이유: 지표 함수마다 되풀이하면 새 지표를
    더할 때 빠뜨리게 되고, 빠뜨린 지표는 **지표판 전용 질문까지 값에 섞어** 조합 선택에 쓴다.
    """

    def measure(spec: MetricSpec, outcomes: Sequence[rag.QuestionOutcome]) -> MetricValue:
        return rag.with_panel_reference(lambda subset: metric(spec, subset, k=TOP_K), outcomes)

    return measure


def _whole(metric: Callable[..., MetricValue]) -> RagMetric:
    """`k`를 받지 않는 RAG 지표에 같은 분리를 씌운다."""

    def measure(spec: MetricSpec, outcomes: Sequence[rag.QuestionOutcome]) -> MetricValue:
        return rag.with_panel_reference(lambda subset: metric(spec, subset), outcomes)

    return measure


def _f1(*, lenient: bool) -> RefinementMetric:
    def measure(spec: MetricSpec, judgements: Sequence[refinement.FieldJudgement]) -> MetricValue:
        return refinement.field_f1(spec, judgements, lenient=lenient)

    return measure


COLLECTION_METRICS: Final[Mapping[str, CollectionMetric]] = {
    "collection.source_success_rate": collection.source_success_rate,
    "collection.zero_item_sources": collection.zero_item_sources,
    "collection.required_field_fill": collection.required_field_fill,
    "collection.detail_loss_rate": collection.detail_loss_rate,
    "collection.duplicate_rate": collection.duplicate_rate,
    "collection.freshness_lag_p90": collection.freshness_lag_p90,
}

INDEXING_METRICS: Final[Mapping[str, IndexingMetric]] = {
    "indexing.index_loss_rate": indexing.index_loss_rate,
}

REFINEMENT_METRICS: Final[Mapping[str, RefinementMetric]] = {
    "refinement.field_f1_strict": _f1(lenient=False),
    "refinement.field_f1_lenient": _f1(lenient=True),
    "refinement.correct_abstention_rate": refinement.correct_abstention_rate,
    "refinement.record_exact_match": refinement.record_exact_match,
}

RAG_METRICS: Final[Mapping[str, RagMetric]] = {
    "rag.recall_at_k": _at_k(rag.recall_at_k),
    "rag.precision_at_k": _at_k(rag.precision_at_k),
    "rag.unjudged_at_k": _at_k(rag.unjudged_at_k),
    "rag.empty_result_correctness": _whole(rag.empty_result_correctness),
    "rag.citation_integrity": _whole(rag.citation_integrity),
    "rag.correct_answer_loss": _whole(rag.correct_answer_loss),
    "rag.candidate_attrition": _whole(rag.candidate_attrition),
    # --- 근거가 어디서 사라지는가, 없는 것을 말하는가 (rag_grounding) ---
    "rag.retrieved_evidence_coverage": _whole(rag_grounding.retrieved_evidence_coverage),
    "rag.context_evidence_coverage": _whole(rag_grounding.context_evidence_coverage),
    "rag.required_fact_accuracy": _whole(rag_grounding.required_fact_accuracy),
    "rag.unverifiable_claim_rate": _whole(rag_grounding.unverifiable_claim_rate),
    "rag.unfounded_assertion_rate": _whole(rag_grounding.unfounded_assertion_rate),
    "rag.unnecessary_withholding_rate": _whole(rag_grounding.unnecessary_withholding_rate),
    # --- 시간 (rag_latency) ---
    "rag.stage_llm_latency_p95": _whole(rag_latency.stage_llm_latency_p95),
    "rag.first_answer_latency_p95": _whole(rag_latency.first_answer_latency_p95),
    "rag.complete_latency_p95": _whole(rag_latency.complete_latency_p95),
    # --- 이 서비스가 하기로 한 일 (rag_service) ---
    "rag.top_fit_hit_rate": _at_k(rag_service.top_fit_hit_rate),
    "rag.top_fit_ratio": _at_k(rag_service.top_fit_ratio),
    "rag.unavailable_exposure_rate": _at_k(rag_service.unavailable_exposure_rate),
    "rag.unverified_shown_as_applicable": _at_k(rag_service.unverified_shown_as_applicable),
    "rag.card_field_error_rate": _at_k(rag_service.card_field_error_rate),
}

#: 구현이 있는 지표 이름 전부. 선언과 이 집합이 어긋나는 것은 검사기가 막는다.
#:
#: 예산 경로의 지표(`rag.answer_faithfulness`·`rag.answer_relevancy`)는 **여기 없다** —
#: 심판을 붙이지 않았으므로 구현도 없다. 선언에만 있고 구현이 없는 상태를 검사기가 허용하는
#: 유일한 경우이고, 그 허용은 `needs_budget = true`로만 성립한다. 그렇게 두는 이유: 자리를
#: 선언에 미리 적어 두면 예산이 생겼을 때 임계부터 다시 논의하지 않아도 된다.
IMPLEMENTED: Final[frozenset[str]] = frozenset(
    {
        *COLLECTION_METRICS,
        *INDEXING_METRICS,
        *REFINEMENT_METRICS,
        *RAG_METRICS,
    }
)
