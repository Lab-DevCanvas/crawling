"""DAG이 오케스트레이터 함수를 **부를 수 있는 모양으로** 부르는지 본다.

## 왜 이 파일이 따로 필요한가

2026-12-11 `daily_digest`의 침묵 감시가 운영에서 죽었다 —
`run_entrypoint() takes 2 positional arguments but 3 were given`. 명령을 하나의 열로 받는
자리에 깃발을 낱개 인자로 흘려 넣은 것이고, **고친 코드가 이미 배포된 뒤 밤 회차에서야**
드러났다.

그때 돌고 있던 어떤 검사도 이것을 볼 수 없었다. DAG 모듈은 오케스트레이터를 불러오므로
단위 테스트가 통째로 불러오지 못하고(`tests/unit/test_*_dag_contract.py` 머리말 참고),
파싱 테스트는 오케스트레이터가 없으면 건너뛰어진다. 그래서 **구문으로** 본다: DAG 파일의
호출 하나하나를 실제 함수의 서명에 묶어 본다.

별표로 펼친 인자(`*flags`)는 길이를 알 수 없다. 받는 쪽에 `*arguments`가 없으면 그것이
들어갈 자리가 몇 개인지 셀 수 없으므로 **통과시키지 않는다** — 바로 그 모양이 운영을 죽였다.
"""

from __future__ import annotations

import ast
import importlib
import inspect
from pathlib import Path

import pytest

from dags._config import REPO_ROOT

DAG_DIRECTORY = REPO_ROOT / "dags"
WATCHED_PREFIX = "scripts.orchestration."


def _imported_names(tree: ast.Module) -> dict[str, str]:
    """그 파일이 오케스트레이터에서 들여온 이름 → 어느 모듈에서 왔는지."""
    found: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
            WATCHED_PREFIX
        ):
            for alias in node.names:
                found[alias.asname or alias.name] = node.module or ""
    return found


def _signature(module_name: str, attribute: str) -> inspect.Signature | None:
    """그 이름이 가리키는 함수의 서명. 함수가 아니면(값·클래스) 보지 않는다."""
    target = getattr(importlib.import_module(module_name), attribute, None)
    if not inspect.isfunction(target):
        return None
    return inspect.signature(target)


def _problem(call: ast.Call, signature: inspect.Signature) -> str:
    """그 호출이 그 서명에 안 묶이는 이유. 묶이면 빈 글."""
    takes_extra_positional = any(
        parameter.kind is inspect.Parameter.VAR_POSITIONAL
        for parameter in signature.parameters.values()
    )
    if not takes_extra_positional and any(
        isinstance(argument, ast.Starred) for argument in call.args
    ):
        return "별표로 펼친 인자를 넘기는데 받는 쪽에 `*arguments`가 없다"
    positional = [object()] * len(call.args)
    keywords = {
        keyword.arg: object() for keyword in call.keywords if keyword.arg is not None
    }
    if any(keyword.arg is None for keyword in call.keywords):
        return ""  # `**무엇`은 열어 볼 수 없다 — 셀 수 있는 것만 본다.
    try:
        signature.bind(*positional, **keywords)
    except TypeError as error:
        return str(error)
    return ""


@pytest.mark.parametrize(
    "dag_file", sorted(DAG_DIRECTORY.glob("*.py")), ids=lambda path: path.name
)
def test_every_orchestrator_call_binds_to_its_real_signature(dag_file: Path) -> None:
    tree = ast.parse(dag_file.read_text(encoding="utf-8"))
    origins = _imported_names(tree)
    broken: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        module_name = origins.get(node.func.id)
        if module_name is None:
            continue
        signature = _signature(module_name, node.func.id)
        if signature is None:
            continue
        reason = _problem(node, signature)
        if reason:
            broken.append(f"{dag_file.name}:{node.lineno} {node.func.id}() — {reason}")
    assert not broken, "DAG의 호출이 실제 서명에 안 묶인다:\n" + "\n".join(broken)
