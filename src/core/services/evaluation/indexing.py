"""
색인 파이프라인의 지표 — 손실과 지연.

역할/범위: 수집이 끝난 것과 검색이 볼 수 있는 것을 견준다. 근거는 docs/evaluation-design.md 4.3절.

## 왜 이 둘인가

색인에도 AI가 없다. 색인이 할 일은 **수집된 것을 빠뜨리지 않고 늦지 않게** 검색 가능한 상태로
옮기는 것뿐이고, 그래서 틀릴 수 있는 방식도 둘이다 — 빠뜨리거나 늦는다.

이 지표가 특히 중요한 이유: 색인 손실은 **검색 결함으로 위장한다.** 항목이 색인에 없으면 검색이
그것을 못 찾는데, 그 증상은 "검색이 이상하다"로 보고된다. 그 둘을 가르는 숫자가 없으면 검색
쪽을 들여다보며 시간을 쓴다.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from src.core.types.evaluation import MetricSpec, MetricValue


@dataclass(frozen=True)
class IndexObservation:
    """한 회차에서 색인을 관측한 것."""

    #: 색인 대상이 되어야 하는, 수집이 끝난 문서 수.
    collected: int
    #: 실제로 검색이 볼 수 있는 문서 수.
    indexed: int
    #: 문서별 (수집 완료 -> 검색 가능) 시간 차, 분 단위.
    lag_minutes: Sequence[float] = ()


def index_loss_rate(spec: MetricSpec, observation: IndexObservation) -> MetricValue:
    """수집은 끝났는데 검색이 보지 못하는 문서의 비율.

    **색인이 더 많은 경우도 손실로 센다.** 수집된 것보다 색인 문서가 많다는 것은 지워졌어야 할
    문서가 남아 있다는 뜻이고, 그 문서는 마감된 공고를 검색 결과에 올린다 — 빠뜨리는 것과
    방향은 다르지만 사용자가 겪는 것은 같은 종류의 틀림이다. 그래서 차의 절대값을 쓴다.
    """
    if observation.collected == 0:
        return MetricValue(spec=spec, value=0.0, sample_size=0, detail={"사유": "수집 문서가 없다"})
    gap = abs(observation.collected - observation.indexed)
    return MetricValue(
        spec=spec,
        value=gap / observation.collected,
        sample_size=observation.collected,
        detail={
            "수집": observation.collected,
            "색인": observation.indexed,
            "방향": "색인이 적다" if observation.indexed < observation.collected else "색인이 많다",
        },
    )


def index_lag_p90(spec: MetricSpec, observation: IndexObservation) -> MetricValue:
    """수집 완료부터 검색 가능까지 걸린 시간의 90분위(분 단위).

    분위를 쓰는 이유는 `collection.freshness_lag_p90`과 같다 — 느린 쪽 꼬리가 사용자가 겪는
    것이고, 평균은 그 꼬리를 숨긴다.
    """
    lags = sorted(observation.lag_minutes)
    if not lags:
        return MetricValue(spec=spec, value=0.0, sample_size=0, detail={"사유": "지연 관측이 없다"})
    index = min(len(lags) - 1, max(0, math.ceil(0.9 * len(lags)) - 1))
    return MetricValue(
        spec=spec,
        value=lags[index],
        sample_size=len(lags),
        detail={"최대": lags[-1], "중앙": lags[len(lags) // 2]},
    )
