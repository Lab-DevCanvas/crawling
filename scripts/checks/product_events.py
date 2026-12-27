"""
제품 분석 이벤트가 선언(`pipelines/product_events.toml`)을 벗어나지 않는지 검사한다.

역할/범위: 선언 자체의 모양과 금지 낱말은 선언을 읽는 모듈(`src/shared/config/product_events.py`)가
거절한다. 이 검사는 그것을 한 번 읽어 보고, **코드가 보내는 것**과 견준다. 실행 중에는 보내는 쪽이
선언 밖의 이벤트를 버리지만, 버려진 이벤트는 대시보드의 빈 칸으로만 드러나므로 CI에서 먼저 막는다.

## 무엇을 위반으로 보는가

1. `.track(...)`을 부르면서 이름이나 속성 이름을 글자 그대로 적지 않은 것. 변수로 넘기면 무엇이
   나가는지 코드만 보고 알 수 없다.
2. 선언에 없거나 서버 것이 아닌 이벤트, 선언에 없는 속성.
3. 서버가 보낸다고 선언했는데 보내는 코드가 없는 이벤트. 그 수치는 영원히 0이고, 0은 "아무도 쓰지
   않는다"로 읽힌다.
4. 선언했는데 문서의 이벤트 표에 없는 이벤트. 읽는 사람은 표에 없는 것을 "남기지 않는다"로 안다.
5. 계정 계열이 받지 않기로 한 이름이 속성에 들어온 것. 그 목록은 프로필 검사가 소유하고 여기서는
   읽기만 한다.
"""

from __future__ import annotations

import ast
from pathlib import Path

from scripts.checks.profile_minimization import FragmentsUnavailable, forbidden_fragments
from scripts.checks.scope import iter_files
from src.shared.config.product_events import (
    ProductEventCatalog,
    ProductEventDeclarationError,
    load_product_events,
)

#: 이벤트를 보낼 수 있는 코드의 폴더.
DEFAULT_ROOTS: tuple[str, ...] = ("src", "scripts")

DECLARATION = Path("pipelines") / "product_events.toml"

#: 이벤트의 뜻을 사람에게 설명하는 문서.
DOCUMENT = Path("docs") / "product-analytics.md"

#: 이벤트를 남기는 메서드의 이름(`src/core/ports/product_analytics.py`). 다른 뜻으로 쓰지 않는다.
METHOD = "track"


def _literal_keys(node: ast.expr) -> list[str] | None:
    """표의 키가 전부 글자 그대로 적혔으면 그 목록, 아니면 `None`."""
    if not isinstance(node, ast.Dict):
        return None
    keys = [
        key.value
        for key in node.keys
        if isinstance(key, ast.Constant) and isinstance(key.value, str)
    ]
    return keys if len(keys) == len(node.keys) else None


def _check_call(
    call: ast.Call, where: str, catalog: ProductEventCatalog, sent: set[str]
) -> list[str]:
    name = call.args[0] if call.args else None
    if (
        len(call.args) != 2
        or call.keywords
        or not isinstance(name, ast.Constant)
        or not isinstance(name.value, str)
    ):
        return [f"{where}: 이벤트 이름과 속성 표를 글자 그대로 차례로 적어야 한다"]
    event = catalog.events.get(name.value)
    if event is None:
        return [f"{where}: 선언에 없는 이벤트 `{name.value}`"]
    if event.owner != "backend":
        return [f"{where}: `{name.value}`는 서버가 보내는 이벤트가 아니다(owner={event.owner})"]
    sent.add(name.value)
    keys = _literal_keys(call.args[1])
    if keys is None:
        return [f"{where}: `{name.value}`의 속성 이름을 글자 그대로 적지 않았다"]
    return [
        f"{where}: `{name.value}`에 선언되지 않은 속성 `{key}`"
        for key in keys
        if key not in event.properties
    ]


def _undocumented(repo_root: Path, catalog: ProductEventCatalog) -> list[str]:
    """문서의 표에 없는 이벤트. 본문에서 한 번 언급한 것은 설명으로 치지 않는다."""
    path = repo_root / DOCUMENT
    if not path.exists():
        return [f"{DOCUMENT.as_posix()}: 이벤트를 설명하는 문서가 없다"]
    # 표의 첫 칸만 본다. 다른 칸은 지표의 계산식처럼 이름을 빌려 쓴 자리다.
    first_cells = "\n".join(
        line.split("|")[1]
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.startswith("|") and line.count("|") > 1
    )
    return [
        f"{DOCUMENT.as_posix()}: 이벤트 표에 `{name}`이 없다"
        for name in catalog.events
        if f"`{name}`" not in first_cells
    ]


def check_repo(repo_root: Path, roots: tuple[str, ...] = DEFAULT_ROOTS) -> list[str]:
    """선언과 코드를 견줘 위반 메시지 목록을 돌려준다."""
    try:
        catalog = load_product_events(repo_root / DECLARATION)
        fragments = forbidden_fragments(repo_root)
    except ProductEventDeclarationError as error:
        return [error.detail]
    except FragmentsUnavailable as error:
        return [str(error)]

    violations = [
        f"{DECLARATION.as_posix()}: 속성 `{name}`에 받지 않는 값의 이름(`{fragment}`)이 들어 있다"
        for name in catalog.properties
        for fragment in fragments
        if fragment in name.lower()
    ]
    sent: set[str] = set()
    for path, relative in iter_files(repo_root, roots, frozenset({".py"})):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=relative)):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == METHOD
            ):
                violations.extend(_check_call(node, f"{relative}:{node.lineno}", catalog, sent))
    violations.extend(
        f"{DECLARATION.as_posix()}: 서버가 보낸다고 선언한 `{name}`을 보내는 코드가 없다"
        for name, event in catalog.events.items()
        if event.owner == "backend" and name not in sent
    )
    violations.extend(_undocumented(repo_root, catalog))
    return violations
