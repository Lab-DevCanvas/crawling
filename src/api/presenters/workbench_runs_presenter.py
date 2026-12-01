"""깨울 수 있는 회차와 깨운 결과를 화면이 쓰는 모양으로 바꾼다.

**넘긴 값을 그대로 돌려준다.** 돌려주지 않으면 사람이 한도를 5로 줄여 돌렸다고 믿는데 그 열이
그 회차의 선언에 없어 버려진 상태를 알 수 없다 — 공급자 호출이 비용인 회차에서 그 오해는 바로
돈이다.
"""

from __future__ import annotations

from collections.abc import Sequence

from src.api.schemas.workbench import (
    RunnableDagListResponse,
    RunnableDagRead,
    RunTriggeredResponse,
)
from src.core.services.evaluation.runs import RunnableDag


def to_runnable_list(
    dags: Sequence[RunnableDag],
    *,
    available: bool,
    reason: str = "",
) -> RunnableDagListResponse:
    return RunnableDagListResponse(
        dags=[
            RunnableDagRead(
                dag_id=dag.dag_id, label=dag.label, params=list(dag.params), why=dag.why
            )
            for dag in dags
        ],
        available=available,
        reason=reason,
    )


def to_run_triggered(dag_id: str, run_id: str, conf: dict[str, object]) -> RunTriggeredResponse:
    return RunTriggeredResponse(dag_id=dag_id, run_id=run_id, conf=conf)
