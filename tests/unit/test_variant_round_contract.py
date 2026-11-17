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
from scripts.orchestration.evaluation import build_variant_command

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
    command = build_variant_command(("decision-binary",), dataset="sample-labelled", limit=5)

    assert "--variants" in command
    assert command[command.index("--variants") + 1] == "decision-binary"
    assert "sample-labelled" in command
    assert "5" in command


def test_the_environment_still_declares_a_default():
    """아무것도 고르지 않았을 때 무엇이 돌았는지 말해 주는 자리가 있어야 한다."""
    config = EvaluationConfig.from_environment()

    assert config.variants, "기본 조합이 비어 있다 — 비운 회차가 무엇을 돌릴지 알 수 없다"
    command = build_variant_command(config.variants)

    for name in config.variants:
        assert name in command


@pytest.mark.parametrize("limit", [0, -1])
def test_a_limit_of_zero_means_everything(limit):
    """0을 "질문 0개"로 읽으면 회차가 아무것도 묻지 않고 성공한다."""
    command = build_variant_command(("baseline",), limit=limit)

    assert "--limit" not in command


def test_the_summary_is_requested_by_default():
    """결과를 **알림으로도** 보기로 했다 — 끄려면 일부러 꺼야 한다."""
    assert "--summary" in build_variant_command(("baseline",))


# ---------------------------------------------------------------------------
# 자르는 방식이 다른 조합 — **세대를 만드는 회차**
#
# 그런 조합은 벡터가 달라 같은 세대에 섞을 수 없다. 시험하려면 그 조합으로 만든 새 세대가
# 있어야 하고, 그것을 만드는 일이 전수 색인 회차다. 만들기만 하고 **전환은 사람이 한다** —
# 시험용 세대가 만들어지자마자 운영 검색에 서면, 비교하려고 돌린 회차가 운영을 바꿔 버린다.
# ---------------------------------------------------------------------------
REINDEX_DAG = CRAWLING_ROOT / "dags" / "reindex_all.py"


def _reindex_arguments() -> dict[str, ast.expr]:
    tree = ast.parse(REINDEX_DAG.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for decorator in node.decorator_list:
                if isinstance(decorator, ast.Call) and getattr(decorator.func, "id", "") == "dag":
                    return {kw.arg: kw.value for kw in decorator.keywords if kw.arg}
    raise AssertionError("@dag(...) 선언을 찾지 못했다")


def test_the_reindex_round_takes_a_variant_and_a_generation():
    params = _reindex_arguments().get("params")

    assert isinstance(params, ast.Dict)
    keys = {key.value for key in params.keys if isinstance(key, ast.Constant)}
    assert {"variant", "generation"} <= keys


def test_the_reindex_round_does_not_switch_the_live_search():
    """전환하는 코드가 있으면 시험용 회차가 운영 검색을 바꾼다."""
    source = REINDEX_DAG.read_text(encoding="utf-8")

    # 세대를 **쓰는** 것은 환경 덮어쓰기뿐이고, 그 기계의 설정 파일을 고치는 코드는 없다.
    assert "SEARCH_INDEX_GENERATION" not in source.replace("params.generation", "")
    assert "사람이" in source, "전환이 사람의 일이라는 사실이 적혀 있지 않다"


def test_the_reindex_round_no_longer_revives_the_standing_worker():
    """되살리면 다음 배포가 그것을 되돌린다 — 둘이 같은 큐를 보기 때문이다."""
    source = REINDEX_DAG.read_text(encoding="utf-8")

    assert "set_worker" not in source
    assert "start_worker" not in source


def test_the_reindex_shell_passes_the_choice_as_environment():
    """배치는 조합·세대를 **설정에서** 읽는다 — 명령줄 플래그가 아니다."""
    from scripts.orchestration.indexing import ComposeTarget, build_reindex_shell

    target = ComposeTarget(
        directory="/d",
        compose_file="c.yml",
        project_name="p",
        profile="batch",
        service="indexer",
        env_files=(".env",),
    )

    command = build_reindex_shell(
        target, max_new_chunks=10, batch_limit=5, variant="context-chunking", generation="ctx-v1"
    )

    assert "-e SEARCH_VARIANT=context-chunking" in command
    assert "-e SEARCH_INDEX_GENERATION=ctx-v1" in command
    # 덮어쓰기는 서비스 이름 **앞**에 와야 한다 — 뒤에 두면 컨테이너의 명령으로 넘어간다.
    assert command.index("-e SEARCH_VARIANT") < command.index("indexer")


def test_an_empty_choice_leaves_the_machine_as_it_is():
    """평범한 쓰임(운영 세대를 다시 만드는 것)에서 환경을 건드리지 않는다."""
    from scripts.orchestration.indexing import ComposeTarget, build_reindex_shell

    target = ComposeTarget(
        directory="/d",
        compose_file="c.yml",
        project_name="p",
        profile="batch",
        service="indexer",
        env_files=(".env",),
    )

    command = build_reindex_shell(target, max_new_chunks=10, batch_limit=5)

    assert "-e " not in command
