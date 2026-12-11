"""직접 들여오는 바깥 묶음이 모두 requirements에 **선언돼** 있는지 검사한다.

## 역할/범위

선언하지 않은 묶음은 보통 **다른 묶음이 딸려 끌어온 덕에** 돌아간다. 그래서 두 가지가 겹칠
때까지 아무 증상이 없다:

- 로컬에는 깔려 있고 CI에도 (아직) 깔려 있어 초록이다.
- 끌어오던 쪽이 그것을 떼는 날, 우리가 고치지 않은 코드가 한꺼번에 깨진다.

깨짐이 우리 변경과 아무 상관이 없어서 찾는 데 가장 오래 걸리는 부류다. 실제로 이 저장소에서
`pyyaml`이 그 상태였다 — 워크플로 파일을 읽는 시험 네 개가 `pre-commit`이 딸려 끌어온
pyyaml로 돌고 있었다.

`ast`로 보는 이유: 주석이나 문서에 적힌 묶음 이름이 아니라 **실제로 들여오는 것**만 세야
한다. 함수 안에서 늦게 들여오는 것(`src/infra/ai_ranking.py`의 `google.auth`)도 똑같이
센다 — 그 줄이 돌 때 묶음이 없으면 똑같이 깨진다.

## 들여오는 이름과 묶음 이름이 다른 것

`import bson`은 `pymongo`가 준다. 그 대응은 `DISTRIBUTION_OF`가 단일 출처다. 새로 생기면
거기에 적는다 — 추측으로 묶음 이름을 만들면 "선언했는데도 위반"이 되어 검사가 믿기지 않게
된다.

## 선언하지 않아도 되는 것

`ALWAYS_PULLED_IN`: 선언된 묶음이 **단단히** 의존하는 것들(fastapi와 starlette, airflow와
jinja2). 이들은 느슨하게 선언하면 오히려 상위 묶음의 좁은 핀과 충돌해 설치가 깨진다. 그래서
"선언하지 않는 쪽"이 맞고, 왜 그런지를 여기에 적어 둔다.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

#: 검사할 뿌리 — 저장소가 돌리는 파이썬 전부.
DEFAULT_ROOTS: tuple[str, ...] = ("src", "scripts", "dags", "tests", "pipelines")

#: 선언을 읽는 파일들. 하나라도 빠뜨리면 선언한 것을 위반으로 부른다.
REQUIREMENT_FILES: tuple[str, ...] = (
    "requirements.txt",
    "requirements-dev.txt",
    "requirements-airflow.txt",
)

#: 저장소 자신의 묶음 — 바깥이 아니다.
LOCAL_PACKAGES: frozenset[str] = frozenset(
    {"src", "scripts", "dags", "tests", "conftest", "pipelines", "marketing"}
)

#: 들여오는 이름 → 그것을 주는 묶음 이름.
DISTRIBUTION_OF: dict[str, str] = {
    "airflow": "apache-airflow",
    "bs4": "beautifulsoup4",
    "bson": "pymongo",
    "dotenv": "python-dotenv",
    "google": "google-auth",
    "jwt": "pyjwt",
    "yaml": "pyyaml",
}

#: 선언된 묶음이 단단히 의존하므로 따로 선언하지 않는 것들 — 이유를 함께 적는다.
ALWAYS_PULLED_IN: dict[str, str] = {
    "starlette": "fastapi가 판을 좁게 고정해서 준다 — 따로 선언하면 그 핀과 충돌한다",
    "jinja2": "airflow와 fastapi가 준다 — 따로 선언하면 그 핀과 충돌한다",
    "pendulum": "apache-airflow가 준다(DAG의 시각 계산이 쓴다) — 따로 선언하면 그 핀과 충돌한다",
}


def _declared(repo_root: Path) -> set[str]:
    """requirements 파일들이 선언한 묶음 이름."""
    names: set[str] = set()
    for name in REQUIREMENT_FILES:
        path = repo_root / name
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            bare = line.split("#")[0].strip()
            if not bare or bare.startswith("-"):
                continue
            names.add(re.split(r"[\[<>=!;~]", bare)[0].strip().lower().replace("_", "-"))
    return names


def _imported(repo_root: Path, roots: tuple[str, ...]) -> dict[str, str]:
    """들여오는 바깥 묶음 → 처음 본 자리(`파일:줄`)."""
    found: dict[str, str] = {}
    for root in roots:
        for file in sorted((repo_root / root).rglob("*.py")):
            try:
                tree = ast.parse(file.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError, OSError):
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    heads = [alias.name.split(".")[0] for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    heads = [node.module.split(".")[0]]
                else:
                    continue
                for head in heads:
                    if head in sys.stdlib_module_names or head in LOCAL_PACKAGES:
                        continue
                    found.setdefault(
                        head, f"{file.relative_to(repo_root).as_posix()}:{node.lineno}"
                    )
    return found


def check_repo(repo_root: Path, roots: tuple[str, ...] = DEFAULT_ROOTS) -> list[str]:
    """선언되지 않은 묶음마다 위반 메시지 하나."""
    declared = _declared(repo_root)
    violations: list[str] = []
    for module, where in sorted(_imported(repo_root, roots).items()):
        if module in ALWAYS_PULLED_IN:
            continue
        # 묶음 이름에서 밑줄과 하이픈은 **같은 것**을 뜻한다(`pydantic_settings`를 들여오고
        # `pydantic-settings`로 선언한다). 고르지 않으면 선언한 것을 위반으로 부른다.
        distribution = DISTRIBUTION_OF.get(module, module).lower().replace("_", "-")
        if any(name == distribution or name.startswith(distribution) for name in declared):
            continue
        violations.append(
            f"{where}: `{module}`을 들여오는데 선언이 없다(묶음 `{distribution}`) — "
            f"{REQUIREMENT_FILES[0]}이나 {REQUIREMENT_FILES[1]}에 적을 것. "
            "묶음 이름이 다르면 `DISTRIBUTION_OF`에, 상위 묶음이 단단히 주는 것이면 "
            "`ALWAYS_PULLED_IN`에 이유와 함께 적는다"
        )
    return violations
