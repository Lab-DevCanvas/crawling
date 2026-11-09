"""회차 문서와 기준선 문서의 계약.

커밋되는 산출물이라 **차이가 읽혀야** 하고, 기준선은 "어느 코드에서 나온 숫자인가"를 들고
있어야 한다. 근거는 docs/evaluation-design.md 6.2절과 7절.
"""

from __future__ import annotations

import json

from src.core.services.evaluation.gate import Status, Verdict
from src.core.services.evaluation.records import (
    DOCUMENT_VERSION,
    baseline_document,
    baseline_values,
    incomparable_scorer,
    previous_breaches,
    run_document,
)
from src.core.types.evaluation import Direction, MetricSpec, MetricValue

SPEC = MetricSpec(
    name="c.rate",
    pipeline="collection",
    direction=Direction.HIGHER_IS_BETTER,
    min_sample_size=1,
    noise_floor=0.0,
    block_relative=0.0,
    block_absolute=0.1,
)


def _run(**overrides: object) -> dict:
    fields: dict = {
        "pipeline": "collection",
        "measured": {
            "c.rate": MetricValue(spec=SPEC, value=0.9, sample_size=13, detail={"나쁜": ["a"]})
        },
        "verdict": Verdict(status=Status.WARN, warnings=("c.rate: 0.95 -> 0.9",)),
        "measured_at": "2026-11-08T12:00:00+09:00",
        "commit": "deadbee",
        "budget_enabled": False,
    }
    fields.update(overrides)
    return run_document(**fields)  # type: ignore[arg-type]


def test_the_document_records_which_commit_produced_the_numbers():
    """적지 않으면, 고장난 동안 뜬 기준선이 정상으로 얼어붙은 것을 나중에 알 수 없다."""
    document = _run()

    assert document["commit"] == "deadbee"
    assert document["measured_at"] == "2026-11-08T12:00:00+09:00"
    assert document["document_version"] == DOCUMENT_VERSION


def test_the_document_diffs_line_by_line():
    """한 줄로 쓰면 숫자 하나가 바뀌어도 줄 전체가 바뀐 것으로 보인다."""
    before = json.dumps(_run(), ensure_ascii=False, indent=2, sort_keys=True).splitlines()
    measured = {"c.rate": MetricValue(spec=SPEC, value=0.8, sample_size=13, detail={"나쁜": ["a"]})}
    after = json.dumps(
        _run(measured=measured), ensure_ascii=False, indent=2, sort_keys=True
    ).splitlines()

    changed = [line for line in after if line not in before]

    # 바뀐 줄이 **정확히 하나**다. 들여쓰기 폭 자체는 계약이 아니라 직렬화 설정의 결과이므로
    # 여기서 고정하지 않는다 — 고정하면 설정을 바꿀 때 뜻이 같은 시험이 깨진다.
    assert len(changed) == 1
    assert changed[0].strip() == '"value": 0.8'


def test_the_baseline_keeps_the_value_and_drops_the_explanation():
    """설명을 들고 가면 기준선 차이에 판정과 무관한 변화가 섞인다."""
    baseline = baseline_document(_run())

    assert baseline["metrics"] == {"c.rate": {"value": 0.9, "sample_size": 13}}
    assert baseline["commit"] == "deadbee"
    assert baseline_values(baseline) == {"c.rate": 0.9}


def test_the_budget_path_is_recorded_on_the_run():
    """무예산 회차와 예산 회차의 지표 집합이 다르므로, 어느 쪽인지 문서가 들고 있어야 한다."""
    assert _run()["budget_enabled"] is False
    assert _run(budget_enabled=True)["budget_enabled"] is True


def test_breaches_round_trip_so_two_consecutive_runs_can_be_counted():
    """넘긴 표를 문서가 들고 있지 않으면 '연속 두 회차'를 셀 방법이 없다."""
    document = _run(verdict=Verdict(status=Status.WARN, breached=frozenset({"c.rate", "c.other"})))

    assert document["breached"] == ["c.other", "c.rate"]
    assert previous_breaches(document) == frozenset({"c.rate", "c.other"})


def test_the_first_run_has_no_previous_breaches():
    """없는 것을 꾸며 내면 처음 재는 순간 실패하는 관문이 된다."""
    assert previous_breaches(None) == frozenset()
    assert previous_breaches({}) == frozenset()


def test_the_scorer_version_travels_with_the_numbers():
    """판이 문서에 없으면 관문은 채점 규칙이 바뀐 사실을 모르고 전과 후를 그대로 견준다."""
    document = _run(scorer_version=7)

    assert document["scorer_version"] == 7
    assert baseline_document(document)["scorer_version"] == 7


def test_a_pipeline_without_a_scorer_has_no_such_column():
    """비워 두면 "판이 없다"와 "판이 0이다"가 같은 모양이 된다."""
    document = _run()

    assert "scorer_version" not in document
    assert "scorer_version" not in baseline_document(document)


def test_a_baseline_from_another_scorer_cannot_be_compared():
    """견주게 두면 규칙을 고친 것이 "지표가 나빠졌다"로 보고된다."""
    baseline = baseline_document(_run(scorer_version=1))

    problem = incomparable_scorer(baseline, scorer_version=2)

    assert problem is not None and "채점기판 1" in problem


def test_the_same_scorer_and_the_absent_cases_are_comparable():
    """없는 기준선과 판을 쓰지 않는 파이프라인을 막으면 첫 회차가 늘 실패한다."""
    baseline = baseline_document(_run(scorer_version=2))

    assert incomparable_scorer(baseline, scorer_version=2) is None
    assert incomparable_scorer({}, scorer_version=2) is None
    assert incomparable_scorer(baseline, scorer_version=None) is None


def test_a_run_records_which_golden_set_it_measured_against():
    """정답집은 이제 사람이 매일 바꾼다 — 어느 상태로 쟀는지 적지 않으면 비교가 무의미해진다.

    월요일의 정답집으로 만든 기준선과 금요일의 정답집으로 잰 회차를 견주면, 그 차이가 **코드
    탓으로** 읽힌다. 증거 파일에는 신선도 관문이 있는데 정답집에는 없었다.
    """
    document = run_document(
        pipeline="rag",
        measured={},
        verdict=Verdict(status="pass", failures=(), warnings=(), breached=frozenset()),
        measured_at="2026-11-09T00:00:00+00:00",
        commit="abc1234",
        budget_enabled=False,
        golden_set={"read_at": "2026-11-09T00:00:00+00:00", "questions": 5, "judged_items": 30},
    )

    assert document["golden_set"]["questions"] == 5
    assert document["golden_set"]["judged_items"] == 30


def test_a_pipeline_without_a_golden_set_has_no_such_column():
    """빈 칸은 "안 썼다"와 "비어 있었다"를 같은 모양으로 만든다."""
    document = run_document(
        pipeline="collection",
        measured={},
        verdict=Verdict(status="pass", failures=(), warnings=(), breached=frozenset()),
        measured_at="2026-11-09T00:00:00+00:00",
        commit="abc1234",
        budget_enabled=False,
    )

    assert "golden_set" not in document
