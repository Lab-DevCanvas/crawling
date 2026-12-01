"""관문의 판정 계약.

이 파일이 고정하는 것은 **무엇이 회차를 실패시키는가**다. 설계에서 가장 위험한 실패는 지표가
나빠지는 것이 아니라 아무것도 재지 않은 채 초록이 되는 것이고, 그 판정은 검사기가 아니라 판정
코드 안에 있어야 한다(검사기는 커밋 시점에 돌고, 이 실패는 실행 시점에 생긴다).
"""

from __future__ import annotations

from src.core.services.evaluation.gate import (
    Status,
    expected_metrics,
    judge,
    panel_only_metrics,
)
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
    needs_human_review: bool = False,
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
        needs_human_review=needs_human_review,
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


def test_a_value_that_is_not_a_number_fails_the_run():
    """NaN은 모든 비교가 거짓이라 잡음 바닥도 차단 경계도 넘지 못한다 — 0으로 나눈 회차가
    조용히 통과한다."""
    spec = _spec()

    verdict = judge(
        declared={spec.name: spec},
        measured={spec.name: _value(spec, float("nan"))},
        baseline={spec.name: 0.9},
        previous_breaches=frozenset({spec.name}),
    )

    assert verdict.status is Status.FAIL
    assert any("수가 아니다" in failure for failure in verdict.failures)


def test_the_declaration_owns_the_thresholds_not_the_value():
    """값이 자기 명세를 들고 오면 **재는 쪽이 관문의 임계를 정한다.**"""
    declared = _spec(block_absolute=0.05)
    forgiving = _spec(block_absolute=5.0, noise_floor=5.0)

    verdict = judge(
        declared={declared.name: declared},
        measured={declared.name: _value(forgiving, 0.1)},
        baseline={declared.name: 0.9},
        previous_breaches=frozenset({declared.name}),
    )

    assert verdict.status is Status.FAIL


def test_a_value_carrying_another_metrics_spec_fails_the_run():
    """이름이 어긋난 값은 다른 지표의 임계로 판정되는 것이라 그 자체가 실패다."""
    spec = _spec("x.metric")
    other = _spec("x.other")

    verdict = judge(
        declared={spec.name: spec},
        measured={spec.name: _value(other, 0.5)},
        baseline={spec.name: 0.5},
    )

    assert verdict.status is Status.FAIL
    assert any("명세를 싣고 왔다" in failure for failure in verdict.failures)


def test_a_round_that_could_not_measure_keeps_the_breach_alive():
    """끊기면 돌파 → 표본 부족 → 돌파가 '연속 두 회차'로 세어지지 않아, 고장이 계속되는 동안
    관문이 영원히 경고에만 머문다."""
    spec = _spec(min_sample_size=5)

    verdict = judge(
        declared={spec.name: spec},
        measured={spec.name: _value(spec, 0.1, sample_size=1)},
        baseline={spec.name: 0.9},
        previous_breaches=frozenset({spec.name}),
    )

    assert verdict.status is Status.FAIL
    assert verdict.breached == frozenset({spec.name})


def test_a_metric_with_no_implementation_warns_instead_of_blocking_forever():
    """늘 빨간 관문은 읽히지 않는다 — 다만 자리만 있다는 사실은 남아야 한다."""
    spec = _spec("x.judge", needs_budget=True)

    verdict = judge(
        declared={spec.name: spec},
        measured={},
        baseline={},
        budget_enabled=True,
        unimplemented=frozenset({spec.name}),
    )

    assert verdict.status is Status.WARN
    assert any("자리만 있고 구현이 없어" in warning for warning in verdict.warnings)


def test_evidence_problems_fail_the_run_before_any_value_is_read():
    """낡은 증거로 낸 초록은 '나빠지지 않았다'가 아니라 '지금을 보지 않았다'다."""
    spec = _spec()

    verdict = judge(
        declared={spec.name: spec},
        measured={spec.name: _value(spec, 1.0)},
        baseline={spec.name: 1.0},
        evidence_problems=("증거가 300시간 전에 모인 것이다",),
    )

    assert verdict.status is Status.FAIL
    assert verdict.failures[0].startswith("증거가")


# --- 기계가 만든 라벨에서 나오는 지표: 재지만 판정에 쓰지 않는 자리 ---------------
#
# 이 묶음이 고정하는 것은 **자기채점을 막는 장치가 선언에서 나온다**는 것이다. 관문 코드에
# 지표 이름을 박으면 지표를 더할 때마다 관문을 고쳐야 하고, 한 번 빠뜨리면 그 지표만 조용히
# 회차를 막는다.


def test_machine_labelled_metrics_do_not_fail_the_run_before_review():
    """라벨을 만든 쪽이 채점의 기준이 되면 평가가 자기를 채점한다."""
    spec = _spec("x.machine", needs_human_review=True)

    verdict = judge(
        declared={spec.name: spec},
        measured={spec.name: _value(spec, 0.1)},
        baseline={spec.name: 1.0},
        previous_breaches=frozenset({spec.name}),
        review_confirmed=False,
    )

    assert verdict.status is Status.WARN, "큰 하락이어도 회차를 실패시키지 않는다"
    assert not verdict.failures
    assert spec.name not in verdict.breached, "차단 사슬에도 들어가지 않는다"


def test_a_panel_only_metric_is_shown_with_its_value():
    """이름만 적으면 그 숫자를 보려고 회차 파일을 열어야 하고, '보이되'의 앞쪽이 약해진다."""
    spec = _spec("x.machine", needs_human_review=True)

    verdict = judge(
        declared={spec.name: spec},
        measured={spec.name: _value(spec, 0.25, sample_size=7)},
        baseline={},
        review_confirmed=False,
    )

    assert any("0.25" in warning and "표본 7" in warning for warning in verdict.warnings)


def test_a_panel_only_metric_is_not_reported_as_undeclared():
    """재기는 했으므로 '선언에 없는 지표'는 거짓이다 — 기대 집합에서만 빼면 그 거짓이 나온다."""
    spec = _spec("x.machine", needs_human_review=True)

    verdict = judge(
        declared={spec.name: spec},
        measured={spec.name: _value(spec, 0.5)},
        baseline={},
        review_confirmed=False,
    )

    assert not any("선언에 없는 지표" in failure for failure in verdict.failures)


def test_a_panel_only_metric_is_not_reported_as_unmeasured_when_absent():
    """판정에 쓰지 않는 지표를 덮개 검사가 요구하면 그 회차는 영구히 빨갛다."""
    spec = _spec("x.machine", needs_human_review=True)

    verdict = judge(declared={spec.name: spec}, measured={}, baseline={}, review_confirmed=False)

    assert not verdict.failures


def test_confirming_review_puts_the_metric_back_under_the_gate():
    """사람이 확인해 주기로 결정하는 날, 바뀌는 것은 이 인자 하나여야 한다."""
    spec = _spec("x.machine", needs_human_review=True)

    verdict = judge(
        declared={spec.name: spec},
        measured={spec.name: _value(spec, 0.1)},
        baseline={spec.name: 1.0},
        previous_breaches=frozenset({spec.name}),
        review_confirmed=True,
    )

    assert verdict.status is Status.FAIL
    assert spec.name in verdict.breached


def test_panel_only_listing_is_empty_once_review_is_confirmed():
    spec = _spec("x.machine", needs_human_review=True)

    assert panel_only_metrics({spec.name: spec}, review_confirmed=False) == frozenset({spec.name})
    assert panel_only_metrics({spec.name: spec}, review_confirmed=True) == frozenset()


def test_human_labelled_metrics_keep_gating_without_passing_the_new_flag():
    """기존 지표가 이 인자를 모르고도 전과 같이 판정되어야 한다."""
    spec = _spec("x.human")

    verdict = judge(
        declared={spec.name: spec},
        measured={spec.name: _value(spec, 0.1)},
        baseline={spec.name: 1.0},
        previous_breaches=frozenset({spec.name}),
    )

    assert verdict.status is Status.FAIL


def test_expected_metrics_drops_machine_labelled_names_before_review():
    machine = _spec("x.machine", needs_human_review=True)
    human = _spec("x.human")
    declared = {machine.name: machine, human.name: human}

    expected = expected_metrics(declared, budget_enabled=False, review_confirmed=False)

    assert expected == frozenset({human.name})


def test_a_short_sample_on_a_panel_only_metric_is_not_a_failure():
    """표본이 작은 것이 정상인 지표가 있다.

    자격 축 지표는 질문이 **필수 조건을 내놓을 때만** 값을 얻는다. 검색은 필수 조건이 없는
    질문에서 자격 판정을 하지 않으므로(그것이 조건 번호를 발명하던 경로를 막은 수정이다),
    "나에게 맞는 정보 찾아줘" 같은 질문은 자격을 `미상`으로 남긴다. 골든셋의 절반 이상이
    그런 질문이라 표본은 선언한 최소치 아래로 떨어질 수 있다.

    그것이 회차를 막으면 **고칠 수 없는 빨간불**이 된다 — 검색이 옳게 동작한 결과이기 때문이다.
    기대 집합에서 빠지는 것이 그 자리를 지킨다.
    """
    spec = _spec("x.machine", needs_human_review=True, min_sample_size=30)

    verdict = judge(
        declared={spec.name: spec},
        measured={spec.name: _value(spec, 0.4, sample_size=3)},
        baseline={},
        review_confirmed=False,
    )

    assert not verdict.failures
    assert not any("표본" in failure for failure in verdict.failures)
