"""
문서가 적어 둔 **DAG 개수**가 실제와 맞는지 본다.

## 왜 이 확인이 필요한가

"DAG 다섯 개"가 안내 문서 다섯 곳에 글자로 적혀 있다. DAG를 하나 더하면 그 다섯을 사람이 따라가야
하고, 빠뜨리면 **문서가 틀린 수를 말한다.** 경로 검사기는 숫자를 보지 않으므로 그 틀림은 아무
검사에도 걸리지 않는다.

틀린 수가 왜 문제인가: 이 문서들은 **처음 오는 사람이 읽는 자리**다(새 에이전트, PR 리뷰어, 다른
팀원). "다섯 개"라고 적혀 있으면 여섯 번째를 못 보고 넘어가거나, 없는 것을 찾는다.

## 무엇을 비교하는가

`@dag`로 DAG를 정의하는 파일 수를 세고, "DAG <수사> 개" 꼴을 적은 문서가 **그 수사**를 쓰는지
본다. 세는 쪽은 `tests/unit/test_dag_thinness.py`가 쓰는 것과 같은 판정이다.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
DAGS_DIR = CRAWLING_ROOT / "dags"

#: 이 저장소 문서가 쓰는 우리말 수사. 범위를 넘기면 그 자리에서 실패한다 — 조용히 통과하면
#: 이 확인이 아무것도 보지 않게 된다.
NUMERALS = {1: "한", 2: "두", 3: "세", 4: "네", 5: "다섯", 6: "여섯", 7: "일곱", 8: "여덟"}

#: "DAG <수사> 개" 꼴을 찾는다.
CLAIM = re.compile(r"DAG (한|두|세|네|다섯|여섯|일곱|여덟) 개")

#: 개수를 적는 안내 문서들.
WATCHED = (
    "README.md",
    "AGENTS.md",
    "docs/README.md",
    "docs/airflow-operations.md",
    "docs/directory-structure.md",
    "docs/airflow-orchestration-plan.md",
)


def _defines_a_dag(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef):
            continue
        for decorator in node.decorator_list:
            target = decorator.func if isinstance(decorator, ast.Call) else decorator
            if isinstance(target, ast.Name) and target.id == "dag":
                return True
    return False


def dag_count() -> int:
    return sum(1 for path in sorted(DAGS_DIR.rglob("*.py")) if _defines_a_dag(path))


def test_the_count_is_readable():
    """셀 수 없으면 아래 확인이 조용히 통과한다."""
    assert dag_count() >= 1
    assert dag_count() in NUMERALS, f"수사 목록에 없는 개수다: {dag_count()}"


def test_every_document_that_claims_a_count_says_the_right_one():
    """틀린 수가 적혀 있으면 처음 오는 사람이 없는 것을 찾거나 있는 것을 못 본다."""
    expected = NUMERALS[dag_count()]
    wrong: list[str] = []

    for relative in WATCHED:
        path = CRAWLING_ROOT / relative
        if not path.is_file():
            continue
        for claimed in set(CLAIM.findall(path.read_text(encoding="utf-8"))):
            if claimed != expected:
                wrong.append(f"{relative}: 'DAG {claimed} 개'(실제 {expected} 개)")

    assert not wrong, "문서가 틀린 DAG 수를 말한다 — " + "; ".join(wrong)


def test_at_least_one_document_states_the_count():
    """아무 문서도 수를 말하지 않으면 이 확인이 아무것도 보지 않는다."""
    stated = [
        relative
        for relative in WATCHED
        if (CRAWLING_ROOT / relative).is_file()
        and CLAIM.search((CRAWLING_ROOT / relative).read_text(encoding="utf-8"))
    ]

    assert stated, "DAG 개수를 적은 안내 문서가 없다"
