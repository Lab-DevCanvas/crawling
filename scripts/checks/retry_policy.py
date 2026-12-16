"""오케스트레이터 작업의 **재시도·상한 정책**을 코드에서 읽어 문서 표와 대조한다.

왜 이 검사가 있는가: 이 저장소의 재시도는 **거의 전부 0**이고, 그것은 사고가 아니라 고른
정책이다 — 색인은 재시도의 소유권을 저장소(작업 상태 테이블)에 두었고, 거기에 Airflow
재시도를 겹치면 같은 실패가 두 번 세어져 공고가 설계보다 빨리 '포기' 상태로 간다. 그 상태는
아무것도 빨갛게 만들지 않는다.

그런데 그 정책이 **어느 문서에도 적혀 있지 않았다.** 다음 사람이 "일시적 오류인데 왜 재시도가
없지?"라며 값을 올리는 일을 막는 것이 글 한 줄뿐이면, 그 글은 읽히지 않는다. 그래서 정책을
표로 적고 이 검사가 코드와 대조한다 — 값을 바꾸는 사람은 **문서를 같이 고치지 않으면 통과하지
못한다**.

함께 보는 두 가지:

- `retries`가 0보다 큰데 `retry_delay`가 없으면 거절한다. 적지 않으면 Airflow 기본값에 기대고,
  그 기본값은 판을 올릴 때 조용히 바뀐다.
- 컨테이너를 띄우는 작업에 `execution_timeout`이 없으면 거절한다. 회차 상한만 있으면 매달린
  작업이 워커 자리를 쥐고, 그 뒤의 회차가 밀린 이유는 아무 곳에도 남지 않는다.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Final

#: 정책 표를 소유하는 문서와 그 표를 여는 머리글.
POLICY_DOCUMENT: Final = "docs/error-handling-and-logging.md"
TABLE_HEADER: Final = "| DAG | 작업 | 재시도 | 간격 | 작업 상한 |"

#: 컨테이너를 띄우는 호출. 이 중 하나를 부르는 작업은 **작업 상한이 있어야** 한다.
CONTAINER_CALLS: Final = ("run_entrypoint", "run_collect", "run_sources", "run_indexing")

_NONE: Final = "없음"


def _duration_minutes(node: ast.AST) -> str:
    """`pendulum.duration(minutes=10)` → `10분`. 읽을 수 없으면 쓰여 있는 글을 그대로."""
    if isinstance(node, ast.Call):
        for keyword in node.keywords:
            if keyword.arg == "minutes" and isinstance(keyword.value, ast.Constant):
                return f"{keyword.value.value!s}분"
    return ast.unparse(node)


def _default_args(decorator: ast.Call) -> dict[str, ast.AST]:
    for keyword in decorator.keywords:
        if keyword.arg == "default_args" and isinstance(keyword.value, ast.Dict):
            return {
                str(key.value): value
                for key, value in zip(keyword.value.keys, keyword.value.values, strict=True)
                if isinstance(key, ast.Constant)
            }
    return {}


def _decorator(node: ast.FunctionDef, name: str) -> ast.expr | None:
    for decorator in node.decorator_list:
        called = decorator.func if isinstance(decorator, ast.Call) else decorator
        # `@task.sensor(...)`처럼 종류를 붙인 장식자도 같은 작업이다.
        if isinstance(called, ast.Attribute) and isinstance(called.value, ast.Name):
            called = called.value if called.value.id == name else called
        if isinstance(called, ast.Name) and called.id == name:
            return decorator
        if isinstance(called, ast.Attribute) and called.attr == name:
            return decorator
    return None


def _calls_a_container(node: ast.FunctionDef) -> bool:
    for inner in ast.walk(node):
        if not isinstance(inner, ast.Call):
            continue
        called = inner.func
        name = called.attr if isinstance(called, ast.Attribute) else getattr(called, "id", "")
        if name in CONTAINER_CALLS:
            return True
    return False


def rows_from_code(repo_root: Path) -> list[tuple[str, str, str, str, str]]:
    """`dags/`에서 읽은 (DAG, 작업, 재시도, 간격, 작업 상한) 줄들 — DAG 이름 순."""
    rows: list[tuple[str, str, str, str, str]] = []
    for path in sorted((repo_root / "dags").glob("*.py")):
        if path.name.startswith("_"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            dag = _decorator(node, "dag")
            if dag is None:
                continue
            shared = _default_args(dag) if isinstance(dag, ast.Call) else {}
            for inner in ast.walk(node):
                if not isinstance(inner, ast.FunctionDef):
                    continue
                task = _decorator(inner, "task")
                if task is None:
                    continue
                keywords = (
                    {k.arg: k.value for k in task.keywords} if isinstance(task, ast.Call) else {}
                )
                retries = keywords.get("retries") or shared.get("retries")
                delay = keywords.get("retry_delay") or shared.get("retry_delay")
                limit = keywords.get("execution_timeout")
                rows.append(
                    (
                        path.stem,
                        inner.name,
                        ast.unparse(retries) if retries is not None else "0",
                        _duration_minutes(delay) if delay is not None else _NONE,
                        ast.unparse(limit) if limit is not None else _NONE,
                    )
                )
    return rows


def rows_from_document(repo_root: Path) -> list[tuple[str, str, str, str, str]]:
    lines = (repo_root / POLICY_DOCUMENT).read_text(encoding="utf-8").splitlines()
    if TABLE_HEADER not in lines:
        return []
    rows: list[tuple[str, str, str, str, str]] = []
    for line in lines[lines.index(TABLE_HEADER) + 2 :]:
        if not line.startswith("|"):
            break
        cells = [cell.strip().strip("`") for cell in line.strip().strip("|").split("|")]
        if len(cells) == 5:
            rows.append((cells[0], cells[1], cells[2], cells[3], cells[4]))
    return rows


def missing_delay(repo_root: Path) -> list[str]:
    return [
        f"{dag}.{task}: 재시도가 {retries}회인데 간격(`retry_delay`)이 없다 — "
        "적지 않으면 Airflow 기본값에 기대고 그 값은 판을 올릴 때 조용히 바뀐다"
        for dag, task, retries, delay, _ in rows_from_code(repo_root)
        if retries not in ("0", "CONFIG.task_retries") and delay == _NONE
    ]


def missing_task_ceiling(repo_root: Path) -> list[str]:
    """컨테이너를 띄우는 작업에 작업 상한이 없으면."""
    violations = []
    for path in sorted((repo_root / "dags").glob("*.py")):
        if path.name.startswith("_"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            task = _decorator(node, "task")
            if task is None or not _calls_a_container(node):
                continue
            keywords = {k.arg for k in task.keywords} if isinstance(task, ast.Call) else set()
            if "execution_timeout" not in keywords:
                violations.append(
                    f"{path.stem}.{node.name}: 컨테이너를 띄우는데 작업 상한"
                    "(`execution_timeout`)이 없다 — 매달리면 워커 자리를 쥔 채 회차 상한까지 간다"
                )
    return violations


def table_drift(repo_root: Path) -> list[str]:
    code = rows_from_code(repo_root)
    document = rows_from_document(repo_root)
    if not document:
        return [
            f"{POLICY_DOCUMENT}에 재시도 정책 표가 없다 — 머리글은 `{TABLE_HEADER}`",
        ]
    if code == document:
        return []
    only_code = [row for row in code if row not in document]
    only_document = [row for row in document if row not in code]
    message = [f"{POLICY_DOCUMENT}의 재시도 정책 표가 `dags/`와 어긋난다"]
    message += [f"  코드에만: {row}" for row in only_code]
    message += [f"  문서에만: {row}" for row in only_document]
    if not only_code and not only_document:
        message.append("  줄 순서가 다르다 — DAG 이름 순으로 적는다")
    return ["\n".join(message)]


RULES: Final = {
    "재시도 간격": missing_delay,
    "작업 상한": missing_task_ceiling,
    "정책 표": table_drift,
}


def check_repo(repo_root: Path) -> list[str]:
    violations: list[str] = []
    for label, rule in RULES.items():
        violations += [f"[{label}] {message}" for message in rule(repo_root)]
    return violations


def rendered_table(repo_root: Path) -> str:
    """문서에 넣을 표. 손으로 적다 틀리지 않게 **코드에서 뽑아** 쓴다."""
    lines = [TABLE_HEADER, "|---|---|---|---|---|"]
    for dag, task, retries, delay, limit in rows_from_code(repo_root):
        lines.append(f"| `{dag}` | `{task}` | {retries} | {delay} | {limit} |")
    return "\n".join(lines)
