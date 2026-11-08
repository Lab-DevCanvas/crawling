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

import math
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


def expected_metrics(
    declared: Mapping[str, MetricSpec],
    *,
    budget_enabled: bool,
    unimplemented: frozenset[str] = frozenset(),
) -> frozenset[str]:
    """이 회차가 재야 하는 지표 이름.

    예산이 필요한 지표는 무예산 경로에서 **빠지는 것이 정상**이므로 기대 집합에서 뺀다. 그것을
    빼지 않으면 무예산 회차가 늘 "지표가 모자라다"로 실패하고, 그러면 관문이 꺼진다.

    **구현이 없는 지표도 뺀다.** 선언에 자리만 있고 구현이 없는 지표(예산 경로에 비워 둔 심판)를
    기대 집합에 두면 그 경로의 회차가 영구히 빨갛고, 늘 빨간 관문은 읽히지 않는다. 다만 빠진
    사실은 경고로 남는다 — 조용히 빼면 "자리만 있다"는 것을 아무도 기억하지 못한다.
    """
    return frozenset(
        name
        for name, spec in declared.items()
        if (budget_enabled or not spec.needs_budget) and name not in unimplemented
    )


def judge(
    *,
    declared: Mapping[str, MetricSpec],
    measured: Mapping[str, MetricValue],
    baseline: Mapping[str, float],
    previous_breaches: frozenset[str] = frozenset(),
    budget_enabled: bool = False,
    unimplemented: frozenset[str] = frozenset(),
    evidence_problems: tuple[str, ...] = (),
) -> Verdict:
    """회차 하나를 판정한다.

    `evidence_problems`는 **증거 자체를 믿을 수 없는 사유**다(낡았다, 모은 시각이 없다).
    값을 보기 전에 실패로 싣는다 — 낡은 증거로 낸 초록은 "나빠지지 않았다"가 아니라 "지금을
    보지 않았다"이고, 그 둘을 숫자가 구별하지 못한다. 그 판단을 부르는 쪽에 두는 이유는 이
    함수가 파일을 모르기 때문이다.

    `baseline`에 없는 지표는 **하락을 판정하지 않는다** — 기준선이 없는 것은 "처음 재는
    지표"이고, 비교할 대상이 없는 것을 나빠졌다고 말할 수는 없다. 다만 그 지표가 기대 집합에
    있는데 재지지 않았다면 그것은 아래 덮개 검사가 잡는다.
    """
    failures: list[str] = list(evidence_problems)
    warnings: list[str] = []
    breached: set[str] = set()

    expected = expected_metrics(
        declared, budget_enabled=budget_enabled, unimplemented=unimplemented
    )
    actual = frozenset(measured)

    for name in sorted(name for name in unimplemented if name in declared):
        warnings.append(f"{name}: 선언에 자리만 있고 구현이 없어 재지 않았다")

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
        # **선언이 임계를 소유한다.** 값이 실어 온 명세를 쓰면 재는 쪽이 자기 임계를 들고 올 수
        # 있고, 그러면 관문이 재는 쪽에 끌려간다. 이름이 어긋난 값은 다른 지표의 임계로
        # 판정되는 것이라 그 자체가 실패다.
        spec = declared[name]
        if value.spec.name != name:
            failures.append(
                f"{name}: 값이 `{value.spec.name}`의 명세를 싣고 왔다 — 다른 지표의 임계로"
                " 판정될 수 있다"
            )
            breached |= previous_breaches & {name}
            continue

        # --- 덮개: 표본이 모자라지 않은가 ---
        if value.sample_size < spec.min_sample_size:
            failures.append(
                f"{name}: 표본 {value.sample_size}개로 최소 {spec.min_sample_size}개에 못 미친다"
                " — 재지 못한 것이지 나빠지지 않은 것이 아니다"
            )
            # 재지 못한 회차가 **차단 사슬을 끊지 않게** 지난 회차의 돌파를 이어 간다. 끊기면
            # 돌파 → 표본 부족 → 돌파가 "연속 두 회차"로 세어지지 않아, 고장이 계속되는 동안
            # 관문이 영원히 경고에만 머문다.
            breached |= previous_breaches & {name}
            continue

        if not math.isfinite(value.value):
            # NaN은 모든 비교가 거짓이라 **잡음 바닥도 차단 경계도 넘지 못한다** — 재는 쪽이
            # 0으로 나눈 회차가 조용히 통과한다.
            failures.append(f"{name}: 값이 수가 아니다({value.value}) — 재는 쪽이 깨졌다")
            breached |= previous_breaches & {name}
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
