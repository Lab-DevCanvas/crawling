"""
잰 값의 모양.

역할/범위: 지표 하나를 한 회차에서 **잰 결과**를 담는다. 무엇을 재고 얼마나 나빠지면 막는지를
정하는 **선언**(`Direction`·`MetricSpec`)은 `src/shared/config/evaluation_metrics.py`가 소유한다 —
그것은 사람이 파일에 적는 설정이고, 설정의 모양은 전 계층이 함께 쓰는 바닥에 있어야 한다.
잰 값을 어떻게 판정하는지는 `src/core/services/evaluation/gate.py`가 소유한다.

설계의 근거는 docs/evaluation-design.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from src.shared.config.evaluation_metrics import Direction, MetricSpec

__all__ = ["Direction", "MetricSpec", "MetricValue"]


@dataclass(frozen=True)
class MetricValue:
    """지표 하나를 한 회차에서 잰 결과."""

    spec: MetricSpec
    value: float
    #: 이 값이 몇 개의 관측에서 나왔는가. 덮개가 판정의 일부라서 값과 함께 다닌다.
    sample_size: int
    #: 지표판이 읽는 설명. **판정에는 쓰지 않는다** — 판정에 쓰면 설명을 늘릴 때마다
    #: 판정이 바뀐다. 커밋되는 산출물에 들어가므로 크기를 작게 유지한다.
    detail: dict[str, object] = field(default_factory=dict)
