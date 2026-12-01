"""
RAG 파이프라인의 지표 — **시간**.

역할/범위: 단계별 공급자 호출 시간과, 사용자 요청부터 첫 답변·완료까지의 시간을 잰다.
후보 집합으로 재는 지표는 같은 폴더 `rag.py`, 근거·사실·주장은 `rag_grounding.py`,
서비스 관점은 `rag_service.py`가 소유한다.

## 이 지표가 전에는 선언되지 않았다

`rag.stage_latency_p90`은 **일부러 선언에서 빠져 있었다** — 검색 서비스가 단계마다 시간을
재지도 내보내지도 않아서, 선언하면 그 지표의 표본이 영구히 0이 되고 덮개가 판정의 일부라서
관문이 영구히 빨갛다. 늘 빨간 관문은 꺼진다.

그래서 이 모듈이 서려면 **검색 경로가 시간을 내보내는 변경이 선행**된다. 그 변경이 없는 동안
이 지표들은 표본 0으로 끝나고, 그 0은 "빠르다"가 아니라 "재지 못했다"다. 값을 0으로 채우지
않는 이유가 그것이다.

## 왜 P50과 P95를 함께 두는가

평균을 쓰지 않는다 — 공급자 호출의 분포는 꼬리가 길어서 평균이 중앙도 최악도 말하지 못한다.
P50은 "보통 이렇다", P95는 "나쁠 때 이렇다"이고, 사용자가 기다리다 떠나는 것은 뒤쪽에서
생긴다. 지표의 **값**은 P95로 두고 P50은 설명에 싣는다: 값 하나만 판정에 쓸 수 있고, 둘 중
회귀를 먼저 드러내는 쪽이 P95다.

## 왜 단계별 값을 하나로 합치지 않고 가장 느린 단계를 쓰는가

단계별 시간을 합치면 **한 단계가 두 배 느려진 것이 전체의 작은 변화로 희석된다.** 그리고
합계는 조합마다 단계 수가 달라 견줄 수 없다(생성 모델 호출이 하나뿐인 조합과 둘인 조합).
그래서 값은 **가장 느린 단계의 P95**이고, 단계별 표는 설명이 갖는다 — 고칠 곳을 가리키는 것이
이 지표의 목적이다.

## 이 숫자는 UI 시각이 아니다

첫 답변·완료 시간의 원래 정의는 화면에 글자가 보인 시점이다. 그 시각은 브라우저에만 있고 이
저장소에는 프런트가 없으므로, **서버가 스트림 이벤트를 내보낸 시각**으로 잰다. 네트워크와
렌더링이 빠진 만큼 늘 낙관적이고, 그 사실을 설명에 적는다 — 적지 않으면 사용자 체감으로
읽힌다.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from src.core.services.evaluation.rag import QuestionOutcome
from src.core.types.evaluation import MetricSpec, MetricValue

#: 서버 스트림 시각으로 쟀다는 사실. 설명에 싣는 문구를 한 곳에서만 적는다 — 세 지표가 같은
#: 한계를 가지므로, 따로 적으면 한쪽만 고쳐져 어느 숫자가 무엇인지 흐려진다.
SERVER_SIDE_NOTE = "서버 스트림 이벤트 시각 — 네트워크·렌더링이 빠져 UI 체감보다 낙관적이다"


def _percentile(values: Sequence[float], fraction: float) -> float:
    """**가장 가까운 순위**(nearest-rank) 백분위.

    보간하지 않는 이유: 보간한 값은 실제로 일어난 적이 없는 시간이고, 표본이 적을 때(지금이
    그렇다) 그 가짜 값이 꼬리를 과소평가한다. 순위를 쓰면 돌려주는 값이 **실측 중 하나**다.
    """
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def _summary(values: Sequence[float]) -> dict[str, float]:
    return {
        "p50": round(_percentile(values, 0.50), 1),
        "p95": round(_percentile(values, 0.95), 1),
    }


def stage_llm_latency_p95(spec: MetricSpec, outcomes: Sequence[QuestionOutcome]) -> MetricValue:
    """가장 느린 단계의 호출 시간 P95(ms). 단계별 P50·P95는 설명이 갖는다.

    표본은 **호출 수**다(질문 수가 아니다) — 재시도가 일어나면 그것도 한 번의 기다림이고,
    질문으로 세면 재시도한 질문이 한 번만 센 질문과 같은 무게가 된다.
    """
    by_stage: dict[str, list[float]] = {}
    retries = 0
    for outcome in outcomes:
        for call in outcome.stage_calls:
            by_stage.setdefault(call.stage, []).append(call.elapsed_ms)
            if call.attempt > 1:
                retries += 1
    if not by_stage:
        return MetricValue(
            spec=spec,
            value=0.0,
            sample_size=0,
            detail={"사유": "단계별 호출 시간이 증거에 없다 — 검색 경로가 내보내지 않았다"},
        )
    summaries = {stage: _summary(values) for stage, values in sorted(by_stage.items())}
    slowest = max(summaries, key=lambda stage: (summaries[stage]["p95"], stage))
    return MetricValue(
        spec=spec,
        value=summaries[slowest]["p95"],
        sample_size=sum(len(values) for values in by_stage.values()),
        detail={
            "가장_느린_단계": slowest,
            "단계별": summaries,
            "재시도_호출": retries,
            "단위": "ms",
        },
    )


def _response_latency(
    spec: MetricSpec,
    outcomes: Sequence[QuestionOutcome],
    *,
    first: bool,
) -> MetricValue:
    values = [
        measured
        for outcome in outcomes
        if outcome.timing is not None
        for measured in (outcome.timing.first_answer_ms if first else outcome.timing.complete_ms,)
        if measured is not None
    ]
    if not values:
        return MetricValue(
            spec=spec,
            value=0.0,
            sample_size=0,
            detail={"사유": "응답 시각이 증거에 없다", "주의": SERVER_SIDE_NOTE},
        )
    summary = _summary(values)
    return MetricValue(
        spec=spec,
        value=summary["p95"],
        sample_size=len(values),
        detail={"p50": summary["p50"], "단위": "ms", "주의": SERVER_SIDE_NOTE},
    )


def first_answer_latency_p95(spec: MetricSpec, outcomes: Sequence[QuestionOutcome]) -> MetricValue:
    """사용자 요청부터 **첫 답변 텍스트**를 내보낸 시각까지의 P95(ms).

    로딩 표시나 스트림 연결 이벤트는 첫 답변으로 세지 않는다 — 그것을 세면 "연결이 빨랐다"가
    "답이 빨랐다"로 읽히고, 그 둘은 사용자에게 전혀 다른 경험이다.
    """
    return _response_latency(spec, outcomes, first=True)


def complete_latency_p95(spec: MetricSpec, outcomes: Sequence[QuestionOutcome]) -> MetricValue:
    """사용자 요청부터 답변을 **모두** 내보낸 시각까지의 P95(ms)."""
    return _response_latency(spec, outcomes, first=False)
