"""관문의 판정 계약.

이 파일이 고정하는 것은 **무엇이 회차를 실패시키는가**다. 설계에서 가장 위험한 실패는 지표가
나빠지는 것이 아니라 아무것도 재지 않은 채 초록이 되는 것이고, 그 판정은 검사기가 아니라 판정
코드 안에 있어야 한다(검사기는 커밋 시점에 돌고, 이 실패는 실행 시점에 생긴다).
"""

from __future__ import annotations

from src.core.services.evaluation.gate import Status, expected_metrics, judge
from src.core.types.evaluation import Direction, MetricSpec, MetricValue


def _spec(
    name: str = "x.metric",
    *,
    direction: Direction = Direction.HIGHER_IS_BETTER,
    min_sample_size: int = 1,
    noise_floor: float = 0.0,
    block_relative: float = 0.0,
    block_absolute: float = 0.1,
    needs_budget: bool = False,
) -> MetricSpec:
    return MetricSpec(
        name=name,
        pipeline="x",
        direction=direction,
        min_sample_size=min_sample_size,
        noise_floor=noise_floor,
        block_relative=block_relative,
        block_absolute=block_absolute,
        needs_budget=needs_budget,
    )


def _value(spec: MetricSpec, value: float, sample_size: int = 10) -> MetricValue:
    return MetricValue(spec=spec, value=value, sample_size=sample_size)


def test_a_metric_that_was_not_measured_fails_the_run():
    """재지 못한 지표를 통과로 두면 '나빠지지 않았다'가 덮개 0에서 나온다."""
    spec = _spec()

    verdict = judge(declared={spec.name: spec}, measured={}, baseline={spec.name: 1.0})

    assert verdict.status is Status.FAIL
    assert any("재지 못한 지표" in failure for failure in verdict.failures)


def test_a_metric_nobody_declared_fails_the_run():
    """선언이 판정의 범위를 정한다 — 선언 밖의 값은 아무 임계도 갖지 않는다."""
    spec = _spec("x.stowaway")

    verdict = judge(declared={}, measured={spec.name: _value(spec, 0.5)}, baseline={})

    assert verdict.status is Status.FAIL
    assert any("선언에 없는 지표" in failure for failure in verdict.failures)


def test_too_few_samples_fails_instead_of_passing():
    """표본이 모자란 지표는 '나빠지지 않았다'가 아니라 '재지 못했다'다."""
    spec = _spec(min_sample_size=30)

    verdict = judge(
        declared={spec.name: spec},
        measured={spec.name: _value(spec, 0.9, sample_size=5)},
        baseline={spec.name: 0.9},
    )

    assert verdict.status is Status.FAIL
    assert any("최소 30개에 못 미친다" in failure for failure in verdict.failures)


def test_a_drop_inside_the_noise_floor_says_nothing():
    """잡음 바닥보다 촘촘한 임계는 회귀가 아니라 잡음에 반응한다."""
    spec = _spec(noise_floor=0.05)

    verdict = judge(
        declared={spec.name: spec},
        measured={spec.name: _value(spec, 0.97)},
        baseline={spec.name: 1.0},
    )

    assert verdict.status is Status.PASS
    assert verdict.warnings == ()


def test_the_first_breach_warns_and_the_second_fails():
    """한 회차로 막으면 만료된 공고 하나가 아무도 건드리지 않은 회차를 빨갛게 만든다."""
    spec = _spec(block_absolute=0.1)
    measured = {spec.name: _value(spec, 0.5)}
    baseline = {spec.name: 1.0}

    first = judge(declared={spec.name: spec}, measured=measured, baseline=baseline)
    assert first.status is Status.WARN
    assert spec.name in first.breached

    second = judge(
        declared={spec.name: spec},
        measured=measured,
        baseline=baseline,
        previous_breaches=first.breached,
    )
    assert second.status is Status.FAIL
    assert any("연속 두 회차" in failure for failure in second.failures)


def test_a_recovered_metric_does_not_carry_its_breach_forward():
    """회복한 지표가 지난 회차의 표를 들고 있으면, 좋아진 회차가 실패한다."""
    spec = _spec(block_absolute=0.1)

    verdict = judge(
        declared={spec.name: spec},
        measured={spec.name: _value(spec, 1.0)},
        baseline={spec.name: 1.0},
        previous_breaches=frozenset({spec.name}),
    )

    assert verdict.status is Status.PASS
    assert verdict.breached == frozenset()


def test_the_looser_of_relative_and_absolute_is_used():
    """기준선이 작은 지표에서 비율만 보면 한 건이 수십 퍼센트가 된다."""
    spec = _spec(block_relative=0.5, block_absolute=0.2)

    # 기준선 0.1에서 비율 경계는 0.05, 절대 경계는 0.2 — 느슨한 쪽(0.2)을 쓰므로
    # 0.09만큼의 하락은 차단 경계를 넘지 않는다.
    assert spec.block_threshold(0.1) == 0.2
    verdict = judge(
        declared={spec.name: spec},
        measured={spec.name: _value(spec, 0.01)},
        baseline={spec.name: 0.1},
    )

    assert verdict.status is Status.WARN
    assert verdict.breached == frozenset()


def test_lower_is_better_counts_a_rise_as_the_drop():
    """방향을 선언에서 읽지 않으면 '손실률이 올라간 것'이 개선으로 보고된다."""
    spec = _spec(direction=Direction.LOWER_IS_BETTER, block_absolute=0.05)

    verdict = judge(
        declared={spec.name: spec},
        measured={spec.name: _value(spec, 0.3)},
        baseline={spec.name: 0.1},
    )

    assert verdict.status is Status.WARN
    assert spec.name in verdict.breached


def test_a_metric_without_a_baseline_warns_but_does_not_fail():
    """처음 재는 지표를 실패로 두면 지표를 더하는 일이 회차를 깨뜨린다."""
    spec = _spec()

    verdict = judge(
        declared={spec.name: spec}, measured={spec.name: _value(spec, 0.5)}, baseline={}
    )

    assert verdict.status is Status.WARN
    assert any("기준선이 없어" in warning for warning in verdict.warnings)


def test_budget_metrics_are_not_expected_without_a_budget():
    """빼지 않으면 무예산 회차가 늘 '지표가 모자라다'로 실패하고, 그러면 관문이 꺼진다."""
    free = _spec("x.free")
    paid = _spec("x.paid", needs_budget=True)
    declared = {free.name: free, paid.name: paid}

    assert expected_metrics(declared, budget_enabled=False) == frozenset({free.name})
    assert expected_metrics(declared, budget_enabled=True) == frozenset(declared)

    verdict = judge(
        declared=declared, measured={free.name: _value(free, 1.0)}, baseline={free.name: 1.0}
    )
    assert verdict.status is Status.PASS
