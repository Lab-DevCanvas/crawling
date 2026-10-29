"""컨테이너·터미널로 글을 내보내는 진입점이 콘솔 출력 인코딩을 고정했는지 검사한다.

역할/범위: 한국어를 출력하는 스크립트는 `scripts/console.py`의 `force_utf8_output()`을 불러야
한다. 부르지 않으면 Windows 기본 콘솔 코드페이지에서 그 출력이 `UnicodeEncodeError`로 죽고,
**하던 일은 이미 끝났는데 종료 코드만 1이 되는** 게이트가 된다. 리눅스/CI는 UTF-8이라 영향이
없어 로컬에서만 조용히 썩는다 — 사람 눈으로는 "왜 내 커밋만 빨간불인가"로 보인다.

이 검사가 필요한 이유는 같은 네 줄이 열 군데 복사돼 있었고 **다섯 군데에 빠져 있었다**는 사실
자체다. 복사로 유지하면 새 스크립트를 더할 때마다 또 빠뜨린다.

판정 기준: `print()` 또는 표준 출력·오류 쓰기에 **ASCII 밖 문자가 들어간 리터럴**이 있으면 그
스크립트는 `force_utf8_output()`을 호출해야 한다. 문서화 문자열에만 한국어가 있는 파일은 대상이
아니다 — 그것은 출력되지 않는다.
"""

from __future__ import annotations

import ast
from pathlib import Path

REQUIRED_CALL = "force_utf8_output"

# 자기 자신은 대상이 아니다 — 가드를 제공하는 쪽이다.
EXEMPT: dict[str, str] = {
    "console.py": "가드를 제공하는 모듈 자체다",
}


def _is_output_call(node: ast.Call) -> bool:
    """표준 출력·오류로 내보내는 호출인가."""
    func = node.func
    if isinstance(func, ast.Name) and func.id == "print":
        return True
    # sys.stdout.write(...) / sys.stderr.write(...)
    if isinstance(func, ast.Attribute) and func.attr == "write":
        target = func.value
        if isinstance(target, ast.Attribute) and target.attr in {"stdout", "stderr"}:
            return True
    return False


def _has_non_ascii_literal(node: ast.AST) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and isinstance(child.value, str):
            if not child.value.isascii():
                return True
    return False


def prints_non_ascii(source: str) -> bool:
    """이 소스가 ASCII 밖 문자를 콘솔로 내보내는가."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _is_output_call(node) and _has_non_ascii_literal(node):
            return True
    return False


def calls_guard(source: str) -> bool:
    """`force_utf8_output()`을 **실제로 호출**하는가(import만 한 것은 아닌가)."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == REQUIRED_CALL:
                return True
            if isinstance(func, ast.Attribute) and func.attr == REQUIRED_CALL:
                return True
    return False


#: 검사 대상 폴더 — 저장소 뿌리 기준의 상대 경로.
#:
#: `scripts/`만 보던 때에 **같은 조건으로 죽는 파일이 그 밖에도 생겼다.** 회차 연기 테스트가
#: 쓰는 컨테이너 진입점이 한국어를 출력하면서 가드를 부르지 않아, 윈도우 콘솔에서 그대로
#: 죽었다. 죽는 조건은 **무엇이 출력되는가**이지 파일이 어느 폴더에 있는가가 아니다.
WATCHED_DIRS: tuple[str, ...] = ("scripts", "dags", "tests/dags/stub", "tests/rehearsal")


def find_violations(repo_root: Path) -> list[str]:
    violations: list[str] = []
    for relative in WATCHED_DIRS:
        directory = repo_root / relative
        if not directory.is_dir():
            continue
        # 하위 디렉터리까지 본다. 최상위만 보면 `scripts/checks/` 같은 폴더의 출력이 빠진다.
        for path in sorted(directory.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            if path.name in EXEMPT:
                continue
            source = path.read_text(encoding="utf-8")
            if prints_non_ascii(source) and not calls_guard(source):
                shown = path.relative_to(repo_root).as_posix()
                violations.append(
                    f"{shown}: ASCII 밖 문자를 출력하는데 "
                    f"`{REQUIRED_CALL}()`을 부르지 않는다 — "
                    f"`from scripts.console import {REQUIRED_CALL}` 후 호출할 것"
                )
    return violations
