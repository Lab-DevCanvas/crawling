"""
회차 하나의 판정 — 관문.

역할/범위: 잰 값들과 기준선을 받아 회차를 통과시키거나 실패시킨다. **재는 일은 하지 않는다**
(각 지표 구현의 몫) — 여기 들어오는 것은 이미 값이다. 그래서 이 파일은 저장소에 접근하지 않고,
데이터베이스 없이 검증된다.

## 집계 점수를 만들지 않는다

가중합으로 숫자 하나를 내면 그 가중치가 곧 가치판단이 되고, 숫자가 움직여도 **무엇 때문에**
움직였는지 말하지 못한다. 그래서 내는 것은 통과/경고/실패와 **사유 목록**이다.

## 덮개가 판정의 일부다

이 설계에서 가장 위험한 실패는 지표가 나빠지는 것이 아니라 **아무것도 재지 않은 채 초록이
되는 것**이다. 정답집이 비거나, 조회가 0건을 돌려주거나, 지표 하나가 예외로 빠지면 "나빠지지
않았다"가 나오는데 그때 덮개는 0이다. 이 저장소에 이미 같은 모양이 있었다 — 열세 소스가 전부
실패해도 신호가 없었다. 그래서 다음 둘은 지표 하락과 **같은 층의 실패**다.

- 어떤 지표의 표본이 그 지표가 선언한 최소치보다 적다
- 실제로 잰 지표의 집합이 그 파이프라인이 선언한 집합과 다르다

이 판정이 검사기가 아니라 여기 있는 이유: 검사기는 커밋 시점에 돌고, 이 실패는 **실행 시점**에
생긴다.

## 한 회차로 차단하지 않는다

차단은 연속 두 회차가 같은 지표에서 깨졌을 때만 성립한다. 한 회차로 막으면, 마감된 공고 하나가
빠져도 아무도 건드리지 않은 회차가 빨갛게 되고 — 그렇게 울리는 관문은 한 달 안에 꺼진다.
그래서 이 함수는 지난 회차가 넘긴 지표 이름들을 받고, 이번 회차가 넘긴 것을 돌려준다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from src.core.types.evaluation import MetricSpec, MetricValue


class Status(StrEnum):
    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"


@dataclass(frozen=True)
class Verdict:
    status: Status
    #: 회차를 실패시킨 사유. 비어 있지 않으면 `status`는 FAIL이다.
    failures: tuple[str, ...] = ()
    #: 지표판에 표시하지만 회차를 실패시키지 않는 사유.
    warnings: tuple[str, ...] = ()
    #: 이번 회차에 차단 경계를 넘은 지표 이름. **다음 회차가 이것을 받아** 연속 두 회차를 센다.
    breached: frozenset[str] = field(default_factory=frozenset)


def expected_metrics(declared: Mapping[str, MetricSpec], *, budget_enabled: bool) -> frozenset[str]:
    """이 회차가 재야 하는 지표 이름.

    예산이 필요한 지표는 무예산 경로에서 **빠지는 것이 정상**이므로 기대 집합에서 뺀다. 그것을
    빼지 않으면 무예산 회차가 늘 "지표가 모자라다"로 실패하고, 그러면 관문이 꺼진다.
    """
    return frozenset(
        name for name, spec in declared.items() if budget_enabled or not spec.needs_budget
    )


def judge(
    *,
    declared: Mapping[str, MetricSpec],
    measured: Mapping[str, MetricValue],
    baseline: Mapping[str, float],
    previous_breaches: frozenset[str] = frozenset(),
    budget_enabled: bool = False,
) -> Verdict:
    """회차 하나를 판정한다.

    `baseline`에 없는 지표는 **하락을 판정하지 않는다** — 기준선이 없는 것은 "처음 재는
    지표"이고, 비교할 대상이 없는 것을 나빠졌다고 말할 수는 없다. 다만 그 지표가 기대 집합에
    있는데 재지지 않았다면 그것은 아래 덮개 검사가 잡는다.
    """
    failures: list[str] = []
    warnings: list[str] = []
    breached: set[str] = set()

    expected = expected_metrics(declared, budget_enabled=budget_enabled)
    actual = frozenset(measured)

    # --- 덮개: 기대한 집합과 실제로 잰 집합이 다른가 ---
    missing = sorted(expected - actual)
    if missing:
        failures.append(f"재지 못한 지표: {', '.join(missing)}")
    unexpected = sorted(actual - expected)
    if unexpected:
        # 선언에 없는 지표가 들어온 것도 실패다. 선언이 판정의 범위를 정하는데, 선언 밖의 값이
        # 섞이면 그 값은 아무 임계도 갖지 않은 채 보고서에만 오른다.
        failures.append(f"선언에 없는 지표: {', '.join(unexpected)}")

    for name in sorted(actual & expected):
        value = measured[name]
        spec = value.spec

        # --- 덮개: 표본이 모자라지 않은가 ---
        if value.sample_size < spec.min_sample_size:
            failures.append(
                f"{name}: 표본 {value.sample_size}개로 최소 {spec.min_sample_size}개에 못 미친다"
                " — 재지 못한 것이지 나빠지지 않은 것이 아니다"
            )
            continue

        if name not in baseline:
            warnings.append(f"{name}: 기준선이 없어 하락을 판정하지 않았다")
            continue

        reference = baseline[name]
        drop = spec.drop_from(reference, value.value)
        if drop <= spec.noise_floor:
            continue

        limit = spec.block_threshold(reference)
        if drop > limit:
            breached.add(name)
            if name in previous_breaches:
                failures.append(
                    f"{name}: {reference:g} -> {value.value:g} (하락 {drop:g},"
                    f" 차단 경계 {limit:g})를 **연속 두 회차** 넘었다"
                )
            else:
                warnings.append(
                    f"{name}: {reference:g} -> {value.value:g} (하락 {drop:g},"
                    f" 차단 경계 {limit:g})를 넘었다 — 다음 회차도 넘으면 실패시킨다"
                )
        else:
            warnings.append(
                f"{name}: {reference:g} -> {value.value:g} (하락 {drop:g},"
                f" 잡음 바닥 {spec.noise_floor:g})"
            )

    if failures:
        status = Status.FAIL
    elif warnings:
        status = Status.WARN
    else:
        status = Status.PASS
    return Verdict(
        status=status,
        failures=tuple(failures),
        warnings=tuple(warnings),
        breached=frozenset(breached),
    )
