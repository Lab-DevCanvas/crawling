"""
오케스트레이터가 읽는 환경값 이름이 **운영 문서와 맞는지** 양방향으로 본다.

왜 필요한가: 기계에 매달린 값은 전부 환경으로 주입하고, 바꾸는 사람은 **문서의 표를 보고**
이름을 찾는다. 그런데 이름은 `dags/_config.py`에 있고 표는 문서에 있어, **한쪽만 고쳐도 아무것도
실패하지 않는다.**

빠뜨리면 두 방향으로 다치는데 증상이 다르다:
- 코드에만 있으면 그 손잡이는 **존재하지만 아무도 모른다** — 기계를 옮기려는 사람이 코드 변경이
  필요하다고 판단한다(실제로 이 항목이 설계안의 미해결 목록에 있었고, 새 손잡이 셋을 더하면서
  문서에 적는 것을 빠뜨렸다).
- 문서에만 있으면 **적힌 대로 넣어도 아무 일도 일어나지 않는다.**
"""

from __future__ import annotations

import ast
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
CONFIG = CRAWLING_ROOT / "dags" / "_config.py"
OPERATIONS = CRAWLING_ROOT / "docs" / "airflow-operations.md"


def _declared_names() -> set[str]:
    """`dags/_config.py`가 `_env(...)`로 읽는 이름 전부."""
    tree = ast.parse(CONFIG.read_text(encoding="utf-8"), filename=str(CONFIG))
    found = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
            continue
        if node.func.id != "_env" or not node.args:
            continue
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            found.add(first.value)
    return found


def _documented_names() -> set[str]:
    """운영 문서가 적어 둔 대문자 환경값 이름 전부."""
    import re

    return set(re.findall(r"`([A-Z][A-Z0-9_]{3,})`", OPERATIONS.read_text(encoding="utf-8")))


def test_the_reader_finds_something():
    """하나도 못 찾으면 이 확인은 **아무것도 대조하지 않는다.**"""
    assert len(_declared_names()) >= 5


def test_every_knob_is_in_the_document():
    """적히지 않은 손잡이는 **존재하지만 아무도 모른다.**"""
    missing = sorted(_declared_names() - _documented_names())

    assert not missing, (
        f"오케스트레이터가 읽지만 {OPERATIONS.name}에 없는 환경값: {missing} — "
        f"바꾸려는 사람이 이 손잡이를 찾지 못한다"
    )


def test_the_document_does_not_promise_knobs_that_do_not_exist():
    """적힌 대로 넣어도 아무 일도 일어나지 않으면, 그 표는 사람을 잘못 이끈다."""
    # 문서는 저장소 밖의 값(서버 쪽 설정)도 언급하므로, 오케스트레이터 접두어가 붙은 것만 본다.
    prefixes = ("COLLECTOR_", "INDEX_", "REFINEMENT_", "EVALUATION_")
    promised = {name for name in _documented_names() if name.startswith(prefixes)}
    unknown = sorted(promised - _declared_names())

    assert not unknown, (
        f"{OPERATIONS.name}에 적혀 있지만 오케스트레이터가 읽지 않는 환경값: {unknown}"
    )
