"""기능별 준비 상태를 **사람이 읽을 줄들**로 바꾼다.

역할/범위: 판정 자체는 `src/shared/config/readiness.py`가 소유하고, 여기는 그 판정을 어떻게
보여주고 무엇을 실패로 볼지를 정한다. CLI(`scripts/check_env_readiness.py`)는 이 결과를 찍기만
한다 — 다른 검사기와 같은 구조다. 이렇게 나눠야 출력 판단을 테스트할 수 있다.

실패 기준: **값을 빠뜨려 꺼진 기능만** 실패로 본다. 스위치로 끈 것은 의도된 상태다. 둘을 같은
실패로 묶으면 일부러 끈 기능 때문에 늘 빨간불이 되고, 그러면 사람이 이 보고를 읽지 않게 된다.
"""

from __future__ import annotations

from src.shared.config.readiness import (
    FeatureState,
    FeatureStatus,
    describe,
    shape_reason,
)
from src.shared.config.settings import Settings

_MARK: dict[FeatureState, str] = {
    FeatureState.READY: "켜짐",
    FeatureState.OFF_BY_SWITCH: "꺼짐(스위치)",
    FeatureState.MISSING_VALUES: "꺼짐(값 없음)",
    FeatureState.BLOCKED_BY_FEATURE: "꺼짐(상위 기능 꺼짐)",
}


def report_lines(statuses: list[FeatureStatus]) -> list[str]:
    """상태 목록을 출력할 줄들로 바꾼다.

    값이 비어 꺼진 기능에는 **어느 키가 비었고 그래서 무엇이 안 되는지**를 함께 붙인다 — 키
    이름만 있으면 그것이 중요한지 판단할 수 없다.
    """
    width = max((len(status.feature.name) for status in statuses), default=0)
    lines: list[str] = []
    for status in statuses:
        lines.append(f"  {status.feature.name:<{width}}  {_MARK[status.state]}")
        if status.state is FeatureState.MISSING_VALUES:
            if status.missing:
                keys = ", ".join(key.upper() for key in status.missing)
                lines.append(f"      비어 있는 값: {keys}")
            # 값이 **있는데 쓸 수 없는** 경우는 따로 적는다. "비어 있다"고 적으면 넣어 둔
            # 사람이 자기 값이 들어갔는지 의심하게 되고, 정작 왜 안 되는지는 알 수 없다.
            for key in status.unusable:
                lines.append(f"      쓸 수 없는 값: {key.upper()} — {shape_reason(key)}")
            lines.append(f"      그래서: {status.feature.when_absent}")
    return lines


def incomplete(statuses: list[FeatureStatus]) -> list[FeatureStatus]:
    """값을 빠뜨려 꺼진 기능만 — 이것만 실패로 본다."""
    return [status for status in statuses if status.state is FeatureState.MISSING_VALUES]


def evaluate(settings: Settings) -> tuple[list[str], list[FeatureStatus]]:
    """출력할 줄들과 실패로 볼 항목들. 네트워크를 타지 않는다."""
    statuses = describe(settings)
    return report_lines(statuses), incomplete(statuses)
