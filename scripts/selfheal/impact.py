"""바뀐 파일이 **어디까지 번지는가**, 그리고 그것을 덮는 시험은 무엇인가 — 모델 없이.

## 어떻게 세는가

파일의 import를 읽어 "누가 누구를 쓰는가"를 만들고, 그것을 거꾸로 따라간다. 바뀐 파일을
쓰는 파일, 그 파일을 쓰는 파일… 번지는 끝까지. 그 집합과 겹치는 `tests/`의 파일이 **돌려야 할
시험**이다.

## 왜 전체 시험으로 충분하지 않은가

전체 수트는 CI에서 약 3분이다. 그래서 "전부 돌리면 되지 않나"가 당연해 보인다. 그런데 루프는
한 사고에서 **여러 번** 돈다(수정안 → 시험 → 실패 → 다시). 그 반복마다 전체를 돌리면 반복이
값싸지 않게 되고, 값싸지 않은 반복은 결국 반복 횟수를 줄이는 쪽으로 타협하게 만든다.

그래서 **고른 시험으로 반복하고, 통과한 뒤 전체 회귀를 한 번** 돌린다(설계안 §2의 흐름). 고른
시험이 놓친 것은 그 회귀가 잡는다 — 선발이 틀려도 틀린 수정이 머지되지는 않는다.

## 왜 import만 보는가

문자열로 불러오는 자리(진입점 글자, 플러그인 이름)는 import로 보이지 않는다. 그것까지 쫓으려면
실행해 봐야 하고, 실행은 이 모듈이 하는 일이 아니다. 놓치는 쪽을 받아들이는 근거는 위와 같다 —
전체 회귀가 마지막에 선다.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Final

#: 관계를 세는 뿌리. `tests/`를 포함하는 이유: 시험이 무엇을 쓰는지를 알아야 시험을 고를 수 있다.
ROOTS: Final[tuple[str, ...]] = ("src", "scripts", "dags", "migrations", "tests")

#: 번지는 깊이 상한. 없으면 공용 모듈 하나가 저장소 전체를 영향 범위로 만들고, 그러면 선발이
#: "전부"가 되어 하는 일이 없어진다. 넘어가면 그 사실을 말한다 — 조용히 자르면 선발이 틀린 것을
#: 아무도 모른다.
MAX_DEPTH: Final = 4


def _module_of(relative: str) -> str:
    """파일 경로 → 점 표기 모듈 이름. 구분자를 점으로 바꾸고, `__init__`은 패키지 이름으로."""
    stem = relative[:-3] if relative.endswith(".py") else relative
    if stem.endswith("/__init__"):
        stem = stem[: -len("/__init__")]
    return stem.replace("/", ".")


def _imports(path: Path) -> set[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return set()
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
            # `from 패키지.모듈 import 이름`에서 그 `이름`이 모듈일 수 있다. 둘 다 담아 두고,
            # 실제로 존재하는 쪽만 아래에서 살아남는다.
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def _files(repo_root: Path) -> dict[str, str]:
    """점 표기 모듈 이름 → 저장소 기준 경로."""
    found: dict[str, str] = {}
    for root in ROOTS:
        base = repo_root / root
        if not base.is_dir():
            continue
        for path in base.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            relative = path.relative_to(repo_root).as_posix()
            found[_module_of(relative)] = relative
    return found


def users(repo_root: Path) -> dict[str, set[str]]:
    """경로 → **그 파일을 쓰는 파일들.** 거꾸로 된 import 그래프다."""
    by_module = _files(repo_root)
    reverse: dict[str, set[str]] = defaultdict(set)
    for relative in by_module.values():
        for imported in _imports(repo_root / relative):
            target = by_module.get(imported)
            if target and target != relative:
                reverse[target].add(relative)
    return reverse


@dataclass(frozen=True)
class Spread:
    """번진 범위와, **다 번지기 전에 멈췄는가.**

    멈춘 사실을 값으로 들고 있는 이유: 조용히 자르면 선발이 좁은 것을 아무도 모르고, 좁은
    선발은 "시험이 통과했다"를 약하게 만든다 — 그것이 전자동의 유일한 관문이다.
    """

    files: frozenset[str]
    truncated: bool


def spread(changed: list[str], repo_root: Path, *, max_depth: int = MAX_DEPTH) -> Spread:
    """바뀐 파일에서 번지는 모든 파일(자신을 포함)."""
    reverse = users(repo_root)
    seen = set(changed)
    frontier = set(changed)
    truncated = False
    for step in range(max_depth):
        nxt = {user for one in frontier for user in reverse.get(one, set())} - seen
        if not nxt:
            break
        seen |= nxt
        frontier = nxt
        truncated = step == max_depth - 1 and bool(
            {user for one in frontier for user in reverse.get(one, set())} - seen
        )
    return Spread(files=frozenset(seen), truncated=truncated)


def tests_for(changed: list[str], repo_root: Path, *, max_depth: int = MAX_DEPTH) -> list[str]:
    """돌려야 할 시험 파일 — 바뀐 파일을 쓰는 것들 중 `tests/`에 있는 것.

    정렬해서 돌려주는 이유: 같은 입력에 같은 순서를 돌려주지 않으면 루프의 로그를 두 번 비교할
    수 없고, 그러면 "같은 선발이었나"를 사람이 눈으로 확인할 수 없다.
    """
    touched = spread(changed, repo_root, max_depth=max_depth).files
    return sorted(one for one in touched if one.startswith("tests/") and one.endswith(".py"))
