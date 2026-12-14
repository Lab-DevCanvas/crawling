"""
예외가 **기계가 읽을 코드를 들고 있는지** 보는 판정.

역할/범위: 파일 내용만 받아 위반 목록을 돌려주는 순수 함수다 — 저장소를 훑고 결과를 출력하는 일은
`scripts/check_error_codes.py`가 맡는다.

## 왜 이 규칙이 필요한가

자동 수정 루프는 터진 오류를 `code`와 `http_status`로 가린다. 코드가 없는 예외는 그 분류에서 전부
한 덩어리가 되고, 루프는 서로 다른 고장을 같은 고장으로 읽는다.

## 그리고 조용한 고장 하나를 더 막는다

`AppError`는 상태를 `http_status`로 들고 있다. 서브클래스가 그것을 `status_code`로 적으면 **아무
오류 없이 무시된다** — 적힌 값이 400이든 503이든 실제로는 상속된 500이 나간다. 그 상태로 루프를
돌리면 요청이 잘못된 경우를 서버 고장으로 읽고 있지도 않은 버그를 쫓는다. 2026-12-12에 그렇게 적힌
예외가 여섯 개 있었고, 그중 둘은 400과 503을 의도한 것이었다.

## 보는 것 세 가지

1. 예외 클래스가 모두 `AppError` 계층을 상속한다.
2. `status_code`라는 이름으로 상태를 적은 클래스가 없다.
3. 두 예외가 같은 `code`를 쓰지 않는다 — 같으면 분류가 둘을 가릴 수 없다.
"""

from __future__ import annotations

import ast
from collections import defaultdict

#: 계층 밖임을 뜻하는 베이스 이름. `AppError` 자신은 `Exception`을 상속해야 하므로 베이스 모듈은
#: 호출부가 제외한다.
_OUTSIDE = ("Exception", "ValueError", "RuntimeError")

#: 이름만으로 예외를 판단하지 않는 이유: 이름에 `Error`가 없어도 예외인 클래스가 있다
#: (`OrchestratorUnavailable`, `RunNotAllowed`).
_EXCEPTION_SUFFIXES = ("Error", "Failure", "Unavailable", "NotAllowed")


def _exception_classes(tree: ast.Module) -> list[ast.ClassDef]:
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        bases = [b.id for b in node.bases if isinstance(b, ast.Name)]
        if node.name.endswith(_EXCEPTION_SUFFIXES) or any(
            b.endswith(("Error", "Exception", "Failure")) for b in bases
        ):
            found.append(node)
    return found


def _assigned(node: ast.ClassDef, name: str) -> list[ast.Assign]:
    return [
        statement
        for statement in node.body
        if isinstance(statement, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == name for t in statement.targets)
    ]


def _check_file(source: str, where: str, *, is_base_module: bool = False) -> list[str]:
    """한 파일의 위반 목록. `is_base_module`이면 계층 소속은 보지 않는다(계층의 뿌리이므로)."""
    violations: list[str] = []
    for node in _exception_classes(ast.parse(source)):
        for statement in _assigned(node, "status_code"):
            violations.append(
                f"{where}:{statement.lineno} {node.name}이 상태를 `status_code`로 적었다 — "
                f"`AppError`가 읽는 이름은 `http_status`다. 적힌 값은 조용히 무시되고 상속된 "
                f"500이 나간다."
            )
        if is_base_module:
            continue
        bases = [b.id for b in node.bases if isinstance(b, ast.Name)]
        if any(b in _OUTSIDE for b in bases):
            violations.append(
                f"{where}:{node.lineno} {node.name}이 `AppError` 계층 밖에 있다 "
                f"(상속: {', '.join(bases)}) — 기계가 읽을 `code`가 없으면 자동 분류가 이 고장을 "
                f"다른 고장과 가릴 수 없다. `src/shared/errors/base.py`의 베이스 중 하나를 "
                f"상속하고 `code`를 선언한다."
            )
    return violations


def _declared_codes(source: str, where: str) -> dict[str, list[str]]:
    """그 파일이 선언한 `code` 값마다 누가 선언했는지."""
    found: dict[str, list[str]] = defaultdict(list)
    for node in _exception_classes(ast.parse(source)):
        for statement in _assigned(node, "code"):
            if isinstance(statement.value, ast.Constant) and isinstance(
                statement.value.value, str
            ):
                found[statement.value.value].append(f"{where} {node.name}")
    return dict(found)


def _shared_codes(declared: dict[str, list[str]]) -> list[str]:
    """여럿이 같은 `code`를 쓰는 경우. 같으면 분류가 그 둘을 가릴 수 없다."""
    return [
        f"code `{code}`를 여럿이 쓴다: {', '.join(owners)}"
        for code, owners in sorted(declared.items())
        if len(owners) > 1
    ]


def check_repo(sources: dict[str, str], base_module: str) -> list[str]:
    """저장소 전체의 위반 목록. `sources`는 {저장소 기준 경로: 파일 내용}이다.

    판정 전체가 이 함수 하나에 있는 이유: 코드 겹침은 **파일 하나만 봐서는 알 수 없다.**
    파일별 판정만 내놓고 합치는 일을 껍데기에 두면, 그 합치는 규칙은 어느 검사에도 걸리지
    않는 자리에 남는다."""
    violations: list[str] = []
    codes: dict[str, list[str]] = defaultdict(list)
    for where, source in sorted(sources.items()):
        violations += _check_file(source, where, is_base_module=where == base_module)
        for code, owners in _declared_codes(source, where).items():
            codes[code] += owners
    return violations + _shared_codes(codes)


def code_count(sources: dict[str, str]) -> int:
    """선언된 서로 다른 `code`의 수. 통과 메시지가 \"무엇을 봤는지\"를 말하게 한다 —
    세어 본 것이 0개인 통과와 43개인 통과는 같은 뜻이 아니다."""
    codes: set[str] = set()
    for where, source in sources.items():
        codes.update(_declared_codes(source, where))
    return len(codes)
