"""조합 시험 회차의 계약 — **무엇을 돌렸는지 모르는 회차를 만들지 않는다.**

`tests/dags/`는 오케스트레이터가 깔린 환경에서만 돌아 개발기에서는 건너뛰어진다. 그런데 이
계약이 깨지는 모습은 "회차는 성공인데 엉뚱한 조합을 쟀다"라서 결과만 보면 드러나지 않는다 —
그래서 어디서나 도는 자리에 둔다(선언 글과 명령 조립을 본다).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from dags._config import EvaluationConfig

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
DAG = CRAWLING_ROOT / "dags" / "evaluate_variants.py"


def _dag_arguments() -> dict[str, ast.expr]:
    tree = ast.parse(DAG.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for decorator in node.decorator_list:
                if isinstance(decorator, ast.Call) and getattr(decorator.func, "id", "") == "dag":
                    return {kw.arg: kw.value for kw in decorator.keywords if kw.arg}
    raise AssertionError("@dag(...) 선언을 찾지 못했다")


def test_the_round_takes_the_variant_as_a_parameter():
    """조합을 환경에만 두면 다른 조합을 시험할 때마다 **배포**가 된다."""
    params = _dag_arguments().get("params")

    assert isinstance(params, ast.Dict)
    keys = {key.value for key in params.keys if isinstance(key, ast.Constant)}
    assert {"variants", "dataset", "limit"} <= keys


def test_the_round_still_has_no_schedule():
    """질문마다 공급자 호출이 비용이다 — 예정 실행은 아무도 읽지 않는 표를 만들며 돈을 쓴다."""
    schedule = _dag_arguments().get("schedule")

    assert isinstance(schedule, ast.Constant) and schedule.value is None


def test_an_empty_variant_list_is_refused_in_the_round():
    """빈 목록을 조용히 기본값으로 바꾸면 무엇을 돌렸는지 모르는 회차가 된다."""
    source = DAG.read_text(encoding="utf-8")

    assert "돌릴 조합을 적지 않았다" in source


def test_the_command_carries_what_the_round_chose():
    config = EvaluationConfig.from_environment()

    command = config.command(("decision-binary",), dataset="sample-labelled", limit=5)

    assert "--variants" in command
    assert command[command.index("--variants") + 1] == "decision-binary"
    assert "sample-labelled" in command
    assert "5" in command


def test_the_command_falls_back_to_the_environment_default():
    """아무것도 고르지 않았을 때 무엇이 돌았는지 말해 주는 자리가 있어야 한다."""
    config = EvaluationConfig.from_environment()

    command = config.command()

    for name in config.variants:
        assert name in command


@pytest.mark.parametrize("limit", [0, -1])
def test_a_limit_of_zero_means_everything(limit):
    """0을 "질문 0개"로 읽으면 회차가 아무것도 묻지 않고 성공한다."""
    command = EvaluationConfig.from_environment().command(("baseline",), limit=limit)

    assert "--limit" not in command


def test_the_summary_is_requested_by_default():
    """결과를 **알림으로도** 보기로 했다 — 끄려면 일부러 꺼야 한다."""
    assert "--summary" in EvaluationConfig.from_environment().command(("baseline",))
