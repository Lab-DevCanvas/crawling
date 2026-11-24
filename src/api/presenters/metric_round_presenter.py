"""지표 회차를 화면이 쓰는 모양으로 바꾼다.

**판정에 쓰인 지표와 지표판에만 오른 지표를 함께 내보낸다.** 가리지 않으면 사람이 임계를
보고 그 지표가 회차를 막는다고 읽는다 — 기계가 만든 라벨에서 나온 지표는 지금 아무것도 막지
않는다(근거는 `docs/evaluation-design.md` 4.1.4).

질문별 원본 출력은 내보내지 않는다. 그 이유는 조합 회차 표현기와 같다 — 회차 스무 개를 그리는
데 수 MB가 오간다.
"""

from __future__ import annotations

from collections.abc import Sequence

from src.api.schemas.workbench import (
    MetricReadingRead,
    MetricRoundListResponse,
    MetricRoundRead,
)
from src.core.types.metric_round import MetricRound


def to_metric_round_list(rounds: Sequence[MetricRound]) -> MetricRoundListResponse:
    return MetricRoundListResponse(
        rounds=[
            MetricRoundRead(
                id=one.id,
                # 사람이 읽는 시각이다. 초까지만 — 밀리초는 화면에서 아무 뜻이 없다.
                created_at=one.created_at.isoformat(timespec="seconds"),
                pipeline=one.pipeline,
                variant=one.variant,
                status=one.status,
                budget_enabled=one.budget_enabled,
                commit=one.commit,
                readings=[
                    MetricReadingRead(
                        name=reading.name,
                        value=reading.value,
                        sample_size=reading.sample_size,
                        gating=reading.gating,
                        detail=reading.detail,
                    )
                    for reading in one.readings
                ],
                failures=list(one.failures),
                warnings=list(one.warnings),
                golden_set=dict(one.golden_set),
            )
            for one in rounds
        ]
    )
