"""
파이프라인 평가 DAG가 **실제로 배포하는 모양**을 고정한다 — 오케스트레이터 없이 확인한다.

이 파일이 따로 필요한 이유는 `tests/unit/test_collection_dag_contract.py`의 머리말과 같다.
파싱 테스트(`tests/dags/`)는 오케스트레이터가 없으면 통째로 건너뛰어지므로, **항상 도는
자리**에서 DAG 파일을 구문으로 읽는다. 모듈을 불러오지 않으므로 오케스트레이터가 필요 없다.
"""

from __future__ import annotations

import ast

import pytest

from dags._config import REPO_ROOT, PipelineEvaluationConfig
from scripts.orchestration.evaluation import (
    DEFAULT_BUDGET,
    DEFAULT_PIPELINES,
    PIPELINE_ENTRYPOINT,
    EvaluationError,
    declared_pipelines,
    pipeline_command,
    pipeline_record,
    pipelines_failure_reason,
    select_pipelines,
)
from tests.unit.test_entrypoint_flags import accepted_flags

DAG_FILE = REPO_ROOT / "dags" / "evaluate_pipelines.py"
DECLARED = ["collection", "indexing", "refinement", "rag"]


@pytest.fixture(scope="module")
def tree() -> ast.Module:
    return ast.parse(DAG_FILE.read_text(encoding="utf-8"), filename=str(DAG_FILE))


def _keywords(call: ast.Call) -> dict[str, ast.expr]:
    return {keyword.arg: keyword.value for keyword in call.keywords if keyword.arg}


def _dag_call(tree: ast.Module) -> ast.Call:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "dag":
            return node
    raise AssertionError("@dag 호출을 찾지 못했다")


def _task_decorator(tree: ast.Module, name: str) -> dict[str, ast.expr]:
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            for decorator in node.decorator_list:
                if isinstance(decorator, ast.Call):
                    return _keywords(decorator)
    raise AssertionError(f"`@task(...)`로 꾸민 {name}을 찾지 못했다")


# ---------------------------------------------------------------------------
# 사람이 누를 때만 돌고, 꺼진 채로 태어난다
# ---------------------------------------------------------------------------
def test_the_dag_has_no_schedule_and_is_born_paused(tree):
    """예산 경로의 호출은 비용이다. 예정 실행이 있거나 깨어난 채 태어나면 사람의 결정 없이 돈다."""
    options = _keywords(_dag_call(tree))

    assert ast.literal_eval(options["schedule"]) is None
    assert ast.literal_eval(options["is_paused_upon_creation"]) is True
    assert ast.literal_eval(options["catchup"]) is False
    assert ast.literal_eval(options["max_active_runs"]) == 1


# ---------------------------------------------------------------------------
# 기본 묶음 — 전부, 예산 없이
# ---------------------------------------------------------------------------
def test_the_default_params_select_everything_and_leave_the_budget_off(tree):
    params = _keywords(_dag_call(tree))["params"]
    assert isinstance(params, ast.Dict)
    names = [key.value for key in params.keys if isinstance(key, ast.Constant)]
    assert sorted(names) == ["budget", "pipelines"]

    # DAG는 이 상수를 그대로 받는다. 상수가 의도한 값인지를 여기서 값으로 못 박는다.
    assert DEFAULT_PIPELINES == []
    assert DEFAULT_BUDGET is False
    assert select_pipelines(DECLARED, DEFAULT_PIPELINES) == DECLARED


def test_the_dag_takes_its_param_defaults_from_the_shared_constants(tree):
    params = _keywords(_dag_call(tree))["params"]
    assert isinstance(params, ast.Dict)
    used = {ast.unparse(value) for value in params.values}

    assert used == {"DEFAULT_PIPELINES", "DEFAULT_BUDGET"}


def test_a_subset_keeps_declaration_order_and_unknown_names_are_rejected():
    assert select_pipelines(DECLARED, ["rag", "collection"]) == ["collection", "rag"]
    with pytest.raises(EvaluationError):
        select_pipelines(DECLARED, ["colection"])


def test_an_empty_declaration_is_a_failure_not_an_empty_round():
    with pytest.raises(EvaluationError):
        declared_pipelines("\n \n")
    assert declared_pipelines("a\n b \n") == ["a", "b"]


# ---------------------------------------------------------------------------
# 한 파이프라인의 실패가 다른 결과를 가리지 않는다
# ---------------------------------------------------------------------------
def test_the_summary_task_runs_even_when_a_mapped_task_fails(tree):
    options = _task_decorator(tree, "summarize")

    assert ast.literal_eval(options["trigger_rule"]) == "all_done"


def test_the_mapped_task_is_not_retried_and_runs_one_at_a_time(tree):
    options = _task_decorator(tree, "evaluate")

    assert ast.literal_eval(options["retries"]) == 0
    assert ast.literal_eval(options["max_active_tis_per_dag"]) == 1


def test_a_failure_comes_back_as_a_value_and_is_named_in_the_summary():
    ok = pipeline_record("collection", 0, "x", 100)
    failed = pipeline_record("rag", 1, "yyyyyyyyyy", 4)
    assert failed["output"] == "yyyy"

    reason = pipelines_failure_reason([ok, failed], DECLARED)

    assert "rag: 관문 실패" in reason
    assert "indexing: 결과를 남기지 못했다" in reason
    assert "collection" not in reason
    assert pipelines_failure_reason([ok], ["collection"]) == ""


def test_a_mapped_slot_without_a_value_counts_as_missing():
    records = [None, pipeline_record("rag", 0, "", 1)]

    reason = pipelines_failure_reason(records, ["rag", "x"])  # type: ignore[list-item]

    assert reason == "x: 결과를 남기지 못했다"


# ---------------------------------------------------------------------------
# 명령 — 진입점이 실제로 받는 인자
# ---------------------------------------------------------------------------
def test_the_command_names_the_entrypoint_and_only_flags_it_accepts():
    """인자 이름이 바뀌면 **회차가 인자 오류로 끝나기 전에** 이 테스트가 먼저 깨진다."""
    entrypoint = "scripts/evaluate_pipelines.py"
    assert PIPELINE_ENTRYPOINT[-1] == entrypoint
    accepted = accepted_flags(entrypoint)
    assert accepted, "받는 인자를 하나도 읽지 못했다 — 이 확인이 공회전한다"

    for budget in (False, True):
        command = pipeline_command("collection", "evaluation/observations", budget=budget)
        passed = {token for token in command if token.startswith("--")}

        assert command[:2] == ("python", entrypoint)
        assert passed <= accepted, f"받지 않는 인자: {sorted(passed - accepted)}"
        assert ("--budget" in command) is budget
        assert command[command.index("--pipeline") + 1] == "collection"
        assert command[command.index("--observations") + 1].endswith("/collection.json")


def test_the_dag_file_builds_its_command_only_through_the_shared_helper():
    """명령을 DAG 파일에서 조립하면 위 대조가 닿지 않는 명령이 생긴다."""
    source = DAG_FILE.read_text(encoding="utf-8")

    assert "pipeline_command(" in source
    assert "--pipeline" not in source


def test_the_real_config_bounds_the_run(monkeypatch):
    for name in (
        "PIPELINE_EVALUATION_MEMORY_LIMIT",
        "PIPELINE_EVALUATION_TIMEOUT_MINUTES",
        "PIPELINE_EVALUATION_ROUND_TIMEOUT_MINUTES",
    ):
        monkeypatch.delenv(name, raising=False)
    config = PipelineEvaluationConfig.from_environment()

    assert config.memory_limit.endswith("m")
    assert config.round_timeout > config.timeout
