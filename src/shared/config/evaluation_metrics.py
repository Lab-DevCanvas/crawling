"""
평가 지표 선언을 읽는다 — `pipelines/evaluation_metrics.toml`의 유일한 해석 지점.

역할/범위: **파일을 읽어 값으로 바꾸는 것만** 한다. 어떤 함수가 그 지표를 실제로 재는지는
등록표(`src/core/services/evaluation/registry.py`)가 정하고, 잰 값을 어떻게 판정하는지는
관문이 정한다. 여기서 등록표를 import하지 않는 이유는 레이어 규칙이기도 하지만, 그래야 선언만
검사하는 도구가 도메인 계층을 끌고 오지 않아도 되기 때문이다.

왜 TOML인가: 표준 라이브러리로 읽는다(`tomllib`). 운영 이미지는 `requirements.txt`만
설치하므로 선언을 읽기 위해 의존성을 더하면 **로컬에서는 되고 운영에서 import가 실패하는**
상태가 만들어진다. 그리고 주석을 쓸 수 있다 — 임계가 왜 그 값인지가 파일 안에 있어야 한다.

모르는 이름과 빠진 값을 조용히 넘기지 않는다. 임계가 빠진 지표에 기본값을 주면 그 지표는
**아무것도 막지 않으면서 보고서에 올라간다** — 정상으로 보이면서 지키지 않는 상태라서, 읽는
시점에 거절한다.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Final

from src.shared.config.settings import CRAWLING_ROOT
from src.shared.errors.base import ConfigurationError


class Direction(StrEnum):
    """어느 쪽이 좋은가. 하락의 방향을 이것으로 정한다."""

    HIGHER_IS_BETTER = "higher_is_better"
    LOWER_IS_BETTER = "lower_is_better"


@dataclass(frozen=True)
class MetricSpec:
    """지표 하나의 선언. 사람이 손으로 고치는 선언 파일에서 읽어 만든다."""

    name: str
    pipeline: str
    direction: Direction
    #: 이 지표가 의미를 가지기 위해 필요한 최소 표본 수. 이보다 적으면 **판정이 실패한다** —
    #: 표본이 모자란 지표는 "나빠지지 않았다"가 아니라 "재지 못했다"다.
    min_sample_size: int
    #: 짝지은 부트스트랩으로 구한, 이 집합 크기에서 탐지할 수 있는 최소 차이. 경고의 경계다.
    #: 이보다 촘촘하게 두면 관문이 회귀가 아니라 잡음에 반응한다.
    noise_floor: float
    #: 차단의 경계 둘. 실제로 쓰는 값은 `max(기준선 * block_relative, block_absolute)` —
    #: 더 느슨한 쪽이다.
    block_relative: float
    block_absolute: float
    #: 사람이 표시한 정답집이 있어야 재는 지표인가.
    needs_golden_set: bool = False
    #: 공급자 호출(=비용)이 있어야 재는 지표인가. 무예산 경로에서는 돌지 않는다.
    needs_budget: bool = False
    #: 분모·분자가 **기계가 만든 라벨**에서 나오는 지표인가.
    #:
    #: 참이면 사람이 표본을 직접 보고 확인해 주기 전까지 관문이 이 지표로 회차를 막지 않고
    #: 지표판에만 올린다. 그렇게 두는 이유: 라벨을 모델이 만들고 그 라벨로 모델의 출력을
    #: 채점하면 **평가가 자기를 채점한다** — 모델이 틀린 라벨을 만들면 그 틀림이 기준이 되고,
    #: 검색이 그 틀림에 맞출 때 숫자가 좋아진다. 그 상태를 숫자만 보고는 가릴 수 없다.
    #:
    #: 지표를 아예 빼지 않는 이유: 빼면 라벨이 쓸모 있는지조차 알 수 없다. 재서 보이되
    #: 판정에는 쓰지 않는 것이 그 둘을 함께 만족하는 유일한 자리다.
    needs_human_review: bool = False

    def drop_from(self, baseline: float, value: float) -> float:
        """기준선 대비 **나빠진 양**. 좋아졌으면 음수다."""
        if self.direction is Direction.HIGHER_IS_BETTER:
            return baseline - value
        return value - baseline

    def block_threshold(self, baseline: float) -> float:
        """이번 회차에서 차단이 성립하는 하락폭."""
        return max(abs(baseline) * self.block_relative, self.block_absolute)


#: 선언 파일의 기본 위치. 테스트는 다른 경로를 넘긴다.
DEFAULT_METRICS_PATH: Final = CRAWLING_ROOT / "pipelines" / "evaluation_metrics.toml"

#: 지표 하나가 반드시 선언해야 하는 열. 기본값을 두지 않는 이유는 머리말에 있다.
REQUIRED_FIELDS: Final = (
    "pipeline",
    "direction",
    "min_sample_size",
    "noise_floor",
    "block_relative",
    "block_absolute",
)


class EvaluationMetricsError(ConfigurationError):
    """선언을 읽을 수 없다. 메시지는 사람이 파일을 고칠 수 있을 만큼 구체적이어야 한다."""

    code = "EVALUATION_METRICS_DECLARATION"


@dataclass(frozen=True)
class MetricDeclaration:
    """선언 파일 전체."""

    #: DAG가 도는 순서이자 보고서의 순서.
    pipeline_order: tuple[str, ...]
    specs: dict[str, MetricSpec]

    def for_pipeline(self, pipeline: str) -> dict[str, MetricSpec]:
        return {name: spec for name, spec in self.specs.items() if spec.pipeline == pipeline}


def _require(table: dict[str, object], name: str) -> None:
    missing = [field for field in REQUIRED_FIELDS if field not in table]
    if missing:
        raise EvaluationMetricsError(
            f"지표 '{name}'에 빠진 열: {', '.join(missing)} — 기본값을 주지 않는다"
            " (임계가 없는 지표는 아무것도 막지 않으면서 보고서에 올라간다)"
        )


def _min_sample_size(raw: object, name: str) -> int:
    """최소 표본. 1보다 작은 선언은 거절한다.

    0을 허용하면 **표본 0으로도 덮개 검사를 통과한다** — 아무것도 재지 않은 회차가 초록이
    되는 것이 이 설계에서 가장 위험한 실패이고, 그 문을 선언이 열어 줄 수는 없다.
    """
    size = int(raw)  # type: ignore[call-overload]
    if size < 1:
        raise EvaluationMetricsError(
            f"지표 '{name}'의 min_sample_size가 {size}다 — 1보다 작으면 표본 0인 회차가"
            " 덮개 검사를 통과한다"
        )
    return size


def _direction(raw: object, name: str) -> Direction:
    try:
        return Direction(str(raw))
    except ValueError:
        allowed = ", ".join(sorted(member.value for member in Direction))
        raise EvaluationMetricsError(
            f"지표 '{name}'의 direction이 '{raw}'다 — 허용되는 값: {allowed}"
        ) from None


def load_declaration(path: Path | None = None) -> MetricDeclaration:
    """선언 파일을 읽는다."""
    target = path or DEFAULT_METRICS_PATH
    try:
        document = tomllib.loads(target.read_text(encoding="utf-8"))
    except OSError as error:
        raise EvaluationMetricsError(f"선언 파일을 읽을 수 없다: {target}") from error
    except tomllib.TOMLDecodeError as error:
        raise EvaluationMetricsError(f"선언 파일의 TOML이 깨졌다: {target} — {error}") from error

    order = tuple(document.get("pipelines", {}).get("order", ()))
    if not order:
        raise EvaluationMetricsError("`[pipelines] order`가 비어 있다 — 무엇을 돌릴지 알 수 없다")

    specs: dict[str, MetricSpec] = {}
    for name, table in document.get("metrics", {}).items():
        _require(table, name)
        pipeline = str(table["pipeline"])
        if pipeline not in order:
            raise EvaluationMetricsError(
                f"지표 '{name}'의 파이프라인 '{pipeline}'이 `[pipelines] order`에 없다"
                " — 선언됐지만 아무 회차에서도 돌지 않는다"
            )
        specs[name] = MetricSpec(
            name=name,
            pipeline=pipeline,
            direction=_direction(table["direction"], name),
            min_sample_size=_min_sample_size(table["min_sample_size"], name),
            noise_floor=float(table["noise_floor"]),
            block_relative=float(table["block_relative"]),
            block_absolute=float(table["block_absolute"]),
            needs_golden_set=bool(table.get("needs_golden_set", False)),
            needs_budget=bool(table.get("needs_budget", False)),
            needs_human_review=bool(table.get("needs_human_review", False)),
        )

    empty = [
        pipeline for pipeline in order if not any(s.pipeline == pipeline for s in specs.values())
    ]
    if empty:
        raise EvaluationMetricsError(
            f"지표가 하나도 없는 파이프라인: {', '.join(empty)}"
            " — 회차가 그 파이프라인에 대해 '나빠지지 않았다'를 덮개 0으로 말하게 된다"
        )
    return MetricDeclaration(pipeline_order=order, specs=specs)


@lru_cache(maxsize=1)
def get_declaration() -> MetricDeclaration:
    """기본 경로의 선언. 과정 중에 파일이 바뀌지 않으므로 한 번만 읽는다."""
    return load_declaration()
