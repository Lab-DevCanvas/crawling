"""
문서가 적어 둔 **DAG 개수**가 실제와 맞는지 본다.

## 왜 이 확인이 필요한가

"DAG 다섯 개"가 안내 문서 다섯 곳에 글자로 적혀 있다. DAG를 하나 더하면 그 다섯을 사람이 따라가야
하고, 빠뜨리면 **문서가 틀린 수를 말한다.** 경로 검사기는 숫자를 보지 않으므로 그 틀림은 아무
검사에도 걸리지 않는다.

틀린 수가 왜 문제인가: 이 문서들은 **처음 오는 사람이 읽는 자리**다(새 에이전트, PR 리뷰어, 다른
팀원). "다섯 개"라고 적혀 있으면 여섯 번째를 못 보고 넘어가거나, 없는 것을 찾는다.

## 무엇을 비교하는가

`@dag`로 DAG를 정의하는 파일 수를 세고, 둘을 본다.

1. **수사를 적은 문서가 그 수사를 쓰는지.** `DAG <수사> 개`뿐 아니라 `DAG <수사> 중`·
   `DAG <수사>이`도 본다 — 꼴을 하나만 보면 다른 꼴로 적힌 틀린 수가 검사의 눈에서 사라진다.
2. **운영 문서의 DAG 표가 모든 DAG를 들고 있는지.** 수사가 맞아도 표에서 한 줄이 빠지면 그
   DAG가 "없는 것"이 된다 — 처음 오는 사람은 표를 읽고, 표에 없는 DAG는 찾지 않는다.

세는 쪽은 `tests/unit/test_dag_thinness.py`가 쓰는 것과 같은 판정이다.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
DAGS_DIR = CRAWLING_ROOT / "dags"

#: 이 저장소 문서가 쓰는 우리말 수사. 범위를 넘기면 그 자리에서 실패한다 — 조용히 통과하면
#: 이 확인이 아무것도 보지 않게 된다.
NUMERALS = {
    1: "한",
    2: "두",
    3: "세",
    4: "네",
    5: "다섯",
    6: "여섯",
    7: "일곱",
    8: "여덟",
    9: "아홉",
    10: "열",
    11: "열한",
    12: "열두",
}

#: 수를 말하는 꼴들. `개`만 보면 `DAG 여섯 중`·`DAG 여섯이 등록되고`처럼 적힌 틀린 수가
#: 검사의 눈에서 사라진다 — 실제로 그렇게 두 문서가 전환 전의 수를 들고 있었다.
CLAIM = re.compile(r"DAG (한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|열한|열두)(?: 개| 중|이 )")

#: **표를 가리키며** 수를 말하는 꼴. `DAG`라는 낱말도 `개`도 없어서 위 표현이 지나친다 —
#: 실제로 `docs/airflow-operations.md`가 같은 문서 안에서 "위 표의 **셋이** 깨어 있으며"와
#: "위 표의 **넷**"을 둘 다 말하고 있었고, 어느 관문도 그것을 잡지 못했다. 맥락 없이 저장소를
#: 어느 관문도 그것을 잡지 못했고, 사람 눈으로만 드러났다.
#:
#: 깨어 있는 DAG 수는 전체 수와 다르므로 **전체와 대조하지 않는다** — 대조하는 상대는
#: `is_paused_upon_creation=False`인 DAG의 수다.
AWAKE_CLAIM = re.compile(r"표의 (하나|둘|셋|넷|다섯|여섯|일곱|여덟|아홉|열)(?:이|가|만|은|는)?")

#: 홀로 서는 꼴의 수사.
STANDALONE_NUMERALS = {
    1: "하나",
    2: "둘",
    3: "셋",
    4: "넷",
    5: "다섯",
    6: "여섯",
    7: "일곱",
    8: "여덟",
    9: "아홉",
    10: "열",
}

#: 개수를 적는 안내 문서들.
WATCHED = (
    "README.md",
    "AGENTS.md",
    "docs/README.md",
    "docs/airflow-operations.md",
    "docs/directory-structure.md",
    "docs/airflow-orchestration-plan.md",
    "docs/deployment-gcp.md",
)

#: DAG 표를 들고 있는 문서와 그 표를 여는 머리글. 이 표가 **모든 DAG를 들고 있어야** 한다.
DAG_TABLE_DOCUMENT = "docs/airflow-operations.md"
DAG_TABLE_HEADER = "| DAG | 언제 도나 | 무엇을 하나 |"

#: 표의 첫 칸에서 DAG 이름을 뽑는다 — 이름은 역따옴표로 적는다.
TABLE_ROW = re.compile(r"^\| `([a-z_]+)`")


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


def _dag_ids() -> set[str]:
    """`dags/`가 실제로 정의하는 DAG 이름들 — 파일 이름이 아니라 `dag_id`다."""
    found: set[str] = set()
    for path in sorted(DAGS_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            target = node.func
            if not (isinstance(target, ast.Name) and target.id == "dag"):
                continue
            for keyword in node.keywords:
                if keyword.arg != "dag_id":
                    continue
                if isinstance(keyword.value, ast.Constant):
                    found.add(str(keyword.value.value))
                # 이름을 상수로 빼 둔 DAG는 그 상수의 값을 찾는다.
                elif isinstance(keyword.value, ast.Name):
                    for assigned in ast.walk(tree):
                        if (
                            isinstance(assigned, ast.Assign)
                            and isinstance(assigned.value, ast.Constant)
                            and any(
                                isinstance(one, ast.Name) and one.id == keyword.value.id
                                for one in assigned.targets
                            )
                        ):
                            found.add(str(assigned.value.value))
    return found


def test_every_dag_has_a_row_in_the_operations_table():
    """표에서 한 줄이 빠지면 그 DAG는 **없는 것이 된다.**

    수사만 보던 동안 하루 요약 DAG가 표와 그림에 한 줄도 없었다. 수는 맞았고 줄이 없었으므로
    아무 검사도 걸리지 않았고, 운영 문서를 읽은 사람은 그 DAG를 찾지 않았다.
    """
    text = (CRAWLING_ROOT / DAG_TABLE_DOCUMENT).read_text(encoding="utf-8")
    body = text[text.index(DAG_TABLE_HEADER) :].splitlines()[2:]
    listed: set[str] = set()
    for line in body:
        if not line.startswith("|"):
            break
        found = TABLE_ROW.match(line)
        if found:
            listed.add(found.group(1))

    assert listed == _dag_ids(), (
        f"{DAG_TABLE_DOCUMENT}의 DAG 표가 실제와 다르다 — "
        f"표={sorted(listed)}, 실제={sorted(_dag_ids())}"
    )


def test_the_table_row_count_matches_the_dag_count():
    """행 수와 실제 수가 같아야 한다 — 한 DAG를 두 줄로 적어도 위 확인은 통과한다."""
    text = (CRAWLING_ROOT / DAG_TABLE_DOCUMENT).read_text(encoding="utf-8")
    body = text[text.index(DAG_TABLE_HEADER) :].splitlines()[2:]
    rows = 0
    for line in body:
        if not line.startswith("|"):
            break
        rows += 1

    assert rows == dag_count(), f"표의 행이 {rows}개인데 DAG는 {dag_count()}개다"


def test_at_least_one_document_states_the_count():
    """아무 문서도 수를 말하지 않으면 이 확인이 아무것도 보지 않는다."""
    stated = [
        relative
        for relative in WATCHED
        if (CRAWLING_ROOT / relative).is_file()
        and CLAIM.search((CRAWLING_ROOT / relative).read_text(encoding="utf-8"))
    ]

    assert stated, "DAG 개수를 적은 안내 문서가 없다"


def _awake_count() -> int:
    """깨어난 채로 태어나는 DAG의 수 — `is_paused_upon_creation=False`인 것."""
    found = 0
    for path in sorted(DAGS_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            target = node.func
            if not (isinstance(target, ast.Name) and target.id == "dag"):
                continue
            for keyword in node.keywords:
                if (
                    keyword.arg == "is_paused_upon_creation"
                    and isinstance(keyword.value, ast.Constant)
                    and keyword.value.value is False
                ):
                    found += 1
    return found


def test_the_awake_count_is_readable():
    """셀 수 없으면 아래 확인이 조용히 통과한다."""
    assert _awake_count() >= 1
    assert _awake_count() in STANDALONE_NUMERALS, f"수사 목록에 없다: {_awake_count()}"


def test_no_document_misstates_how_many_are_awake():
    """**사람 눈으로만 잡히던 부류.** 표를 가리키며 수를 말하는 꼴은 `DAG`도 `개`도 없어서
    기존 확인이 지나쳤다.

    실제로 `docs/airflow-operations.md`가 한 문서 안에서 "표의 셋이 깨어 있으며"와 "표의 넷"을
    둘 다 말하고 있었다. 깨어 있는 수가 틀리면 읽는 사람은 **지금 돌고 있는 것**을 잘못 안다 —
    멈춘 줄 알고 손으로 돌리면 겹치고, 돌는 줄 알고 두면 아무도 그 일을 하지 않는다.
    """
    expected = STANDALONE_NUMERALS[_awake_count()]
    wrong: list[str] = []

    for relative in WATCHED:
        path = CRAWLING_ROOT / relative
        if not path.is_file():
            continue
        for claimed in set(AWAKE_CLAIM.findall(path.read_text(encoding="utf-8"))):
            if claimed != expected:
                wrong.append(f"{relative}: '표의 {claimed}'(깨어 있는 것은 {expected})")

    assert not wrong, "문서가 깨어 있는 DAG 수를 틀리게 말한다 — " + "; ".join(wrong)
