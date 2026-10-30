"""
오케스트레이터가 읽는 환경값 **이름만** 뽑아 한 줄에 하나씩 출력한다.

실행법:
    python scripts/orchestrator_env_names.py

    값은 읽지 않는다 — 값을 채우는 일은 `scripts/render_orchestrator_env.sh`가 한다.

## 왜 이름을 코드에서 뽑는가

그 이름들은 `dags/_config.py` 안에서만 쓰이고, 그 환경에는 `Settings`가 없다(오케스트레이터는
이 저장소의 의존성을 공유하지 않는다). 그래서 이름 목록을 **손으로 다시 적으면** 손잡이를 하나
더하면서 목록에 넣는 것을 빠뜨릴 수 있고, 그러면 비밀값 저장소에 값을 넣어도 **그 기계에
도달하지 않는다** — 기능만 조용히 꺼진 채 배포가 성공한다. 이 저장소는 그 부류의 결함을 이미
겪었다.

이름이 문서의 표와 맞는지는 `tests/unit/test_orchestrator_env_names_documented.py`가 본다. 이
스크립트는 같은 출처(`dags/_config.py`)에서 같은 방식으로 읽으므로, 그 셋이 어긋날 수 없다.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

CONFIG = REPO_ROOT / "dags" / "_config.py"

#: 이름을 꺼내는 호출. `dags/_config.py`가 환경을 읽는 유일한 통로다.
READER = "_env"


def declared_names(source: str) -> list[str]:
    """`_env("NAME", ...)` 호출의 첫 인자를 모은다 — 정렬해서 돌려준다."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        callee = node.func
        name = callee.id if isinstance(callee, ast.Name) else getattr(callee, "attr", "")
        if name != READER or not node.args:
            continue
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            found.add(first.value)
    return sorted(found)


def main() -> int:
    force_utf8_output()
    names = declared_names(CONFIG.read_text(encoding="utf-8"))
    if not names:
        print("이름을 하나도 찾지 못했다 — 환경을 읽는 통로가 바뀌었을 수 있다", file=sys.stderr)
        return 1
    for name in names:
        print(name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
