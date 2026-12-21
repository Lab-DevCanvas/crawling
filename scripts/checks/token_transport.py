"""
요청에서 토큰을 꺼내는 자리가 하나인지 검사한다.

역할/범위: `src/api/auth/transport.py` 하나만 "토큰이 요청의 어디에 실려 오는가"를 안다
(docs/accounts-and-auth.md). 다른 파일이 요청 헤더를 직접 들여다보면 그 지식이 두 벌이 된다.

## 왜 테스트로는 부족한가

이 저장소에는 엔드포인트 분류와 인가 동작을 고정하는 테스트가 이미 있다
(`tests/unit/test_operator_switch.py`). 그런데 그 테스트는 **지금 토큰을 어떻게 꺼내는가**를
보지 않는다 — 라우터가 헤더를 직접 읽어 자기만의 방식으로 인증을 흉내내도 응답이 같으면 통과한다.

그 상태가 실제로 문제가 되는 시점은 한참 뒤다. 서버에 TLS가 생겨 `httpOnly` 쿠키로 옮기려 할 때,
추출이 흩어져 있으면 모든 자리를 찾아 고쳐야 하고 **한 곳을 빠뜨리면 그 경로만 옛 방식으로
남는다.** 그 경로는 여전히 동작하므로 테스트도 통과하고, 아무도 알아채지 못한다. 그래서 동작이
아니라 **구조**를 보는 검사가 따로 필요하다.

## 무엇을 위반으로 보는가

`src/api/` 안에서, 아래 둘을 `transport.py` 밖에서 하는 것.

| 위반 | 왜 |
|---|---|
| `request.headers`나 `request.cookies`를 읽는다 | 토큰을 어디서 꺼내는지 아는 자리가 둘이 된다 |
| `"Authorization"` 문자열을 쓴다 | 헤더 이름을 아는 자리가 둘이 되고, 바꿀 때 한쪽이 남는다 |

**토큰과 무관한 헤더를 이름으로 읽는 것은 대상이 아니다.** `request.headers.get("content-type")`처럼
이름을 글자 그대로 적은 읽기는 토큰의 자리를 아는 일이 아니다. 헤더 묶음을 통째로 넘기거나 이름을
변수로 적으면 무엇을 읽는지 알 수 없으므로 그대로 위반이다. 쿠키는 이름과 무관하게 위반이다.

**응답 헤더는 대상이 아니다.** `response.headers[...]`로 값을 **싣는** 것은 다른 일이고, 실제로
상관관계 ID를 그렇게 넣는다. 그래서 이름이 `request`인 대상의 `.headers`만 본다.

**`src/infra/`는 대상이 아니다.** 거기서 `Authorization`은 외부 공급자에게 **보내는** 헤더이고,
우리 요청에서 꺼내는 것과 방향이 반대다.

## docstring과 주석은 위반이 아니다

`ast`로 검사하므로 주석은 애초에 보이지 않고, docstring은 명시적으로 건너뛴다 — 설계 근거를 적는
글에서 헤더 이름을 언급하지 못하게 하면, 그 이유를 적을 자리가 사라진다.
"""

from __future__ import annotations

import ast
from pathlib import Path

from scripts.checks.scope import iter_files

PY_SUFFIXES: frozenset[str] = frozenset({".py"})

#: 검사 대상. API 표면만 본다 — 요청을 받는 계층이 여기다.
DEFAULT_ROOTS: tuple[str, ...] = ("src/api",)

#: 규칙이 가리키는 바로 그 한 자리. 유예가 아니라 **규칙의 정의**다 — 어딘가 한 곳은 실제로
#: 헤더를 읽어야 하고, 이 규칙은 그 한 곳을 여기로 고정하는 규칙이다.
EXEMPT: frozenset[str] = frozenset(
    {
        "src/api/auth/transport.py",
        # 요청의 **출처**를 보는 자리다 — 토큰을 꺼내지 않는다.
        #
        # 이것도 유예가 아니라 규칙의 정의다. 이 규칙이 고정하려는 것은 "토큰이 어디에 실려
        # 오는가를 아는 자리가 하나"인데, 여기서 읽는 `Sec-Fetch-Site`·`Origin`은 토큰이 아니라
        # **이 요청이 어디서 시작됐는가**이고 그 지식 또한 이 한 곳에만 있다. 그 둘을 한 파일에
        # 합치면 "토큰이 실려 오는 자리"라는 그 파일의 뜻이 흐려진다.
        "src/api/auth/csrf.py",
    }
)

#: 요청 객체로 쓰이는 이름. 이 이름의 속성만 본다(응답 쪽 쓰기는 다른 일이다).
REQUEST_NAMES: frozenset[str] = frozenset({"request", "req"})

#: 토큰이 실려 올 수 있는 자리.
#:
#: **쿠키가 여기 있는 이유**: 토큰이 `Authorization` 헤더로만 오던 때에는 헤더만 보면 됐다.
#: 지금은 쿠키로도 온다 — 쿠키를 보지 않으면 규칙이 절반만 남고, 라우터가 `request.cookies`를
#: 직접 읽어 자기만의 방식으로 인증을 흉내내도 이 검사가 통과한다. 그 상태는 응답이 같으므로
#: 테스트도 통과한다. 감사에서 실제로 그 구멍이 드러났다.
CARRIER_ATTRIBUTES: frozenset[str] = frozenset({"headers", "cookies"})

#: 실어 오는 자리의 **이름**을 아는 곳도 하나여야 한다. 헤더 이름은 대소문자를 가리지 않는다
#: — 규격이 그렇다. 쿠키 이름은 가린다.
HEADER_NAME = "authorization"
COOKIE_NAMES: frozenset[str] = frozenset({"taco_access", "taco_refresh"})


def _reads_another_header(node: ast.Attribute, parents: dict[int, ast.AST]) -> bool:
    """토큰이 아닌 헤더 하나를 글자 그대로 적은 이름으로 읽는가."""
    getter = parents.get(id(node))
    call = parents.get(id(getter)) if isinstance(getter, ast.Attribute) else None
    if (
        node.attr != "headers"
        or not isinstance(getter, ast.Attribute)
        or getter.attr != "get"
        or not isinstance(call, ast.Call)
        or not call.args
    ):
        return False
    name = call.args[0]
    return (
        isinstance(name, ast.Constant)
        and isinstance(name.value, str)
        and name.value.lower() not in {HEADER_NAME, "cookie"}
    )


def _docstring_nodes(tree: ast.AST) -> set[int]:
    """docstring인 문자열 노드의 id. 설계 근거를 적는 글은 위반이 아니다."""
    ids: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        body = getattr(node, "body", [])
        if not body:
            continue
        first = body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
            if isinstance(first.value.value, str):
                ids.add(id(first.value))
    return ids


def check_file(path: Path, *, display: str) -> list[str]:
    """파일 하나가 요청 헤더를 직접 들여다보는지 검사한다."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError as exc:
        return [f"{display}: 파싱 실패({exc})"]

    skip = _docstring_nodes(tree)
    parents = {id(child): one for one in ast.walk(tree) for child in ast.iter_child_nodes(one)}
    violations: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and node.attr in CARRIER_ATTRIBUTES
            and isinstance(node.value, ast.Name)
            and node.value.id in REQUEST_NAMES
            and not _reads_another_header(node, parents)
        ):
            violations.append(
                f"{display}:{node.lineno}: `{node.value.id}.{node.attr}`를 직접 읽는다 — "
                f"토큰을 꺼내는 자리는 src/api/auth/transport.py 하나다"
            )
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and (node.value.lower() == HEADER_NAME or node.value in COOKIE_NAMES)
            and id(node) not in skip
        ):
            violations.append(
                f"{display}:{node.lineno}: `{node.value}` 이름을 직접 쓴다 — "
                f"토큰이 실려 오는 자리의 이름을 아는 곳은 src/api/auth/transport.py 하나다"
            )
    return sorted(set(violations))


def check_repo(repo_root: Path, roots: tuple[str, ...] = DEFAULT_ROOTS) -> list[str]:
    """`roots` 아래의 파이썬 파일 전체를 검사해 위반 메시지 목록을 반환한다."""
    violations: list[str] = []
    for path, relative in iter_files(repo_root, roots, PY_SUFFIXES, EXEMPT):
        violations.extend(check_file(path, display=relative))
    return violations
