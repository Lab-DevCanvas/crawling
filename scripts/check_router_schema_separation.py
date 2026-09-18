"""
`src/api/routers/*.py`의 레이어 위반을 검사하는 CLI 진입점(CI가 이 경로를 실행한다).

역할/범위: 실제 규칙 구현은 `scripts/checks/router_rules.py`에 있고, 이 파일은 인자 파싱과
종료 코드만 담당한다. 어떤 규칙이 있는지와 각 규칙이 금지하는 것은 그 모듈의 docstring 표를,
CI 연결 현황은 `docs/ci-cd.md`를 본다.

실행법:
    python scripts/check_router_schema_separation.py [--rule <이름>]... [--all-rules] [디렉터리...]

`--rule`/`--all-rules`를 생략하면 `router_rules.DEFAULT_RULES`(CI가 켠 규칙)만 검사한다.
디렉터리를 생략하면 `src/api/routers/`를 검사한다. 위반이 있으면 stderr에 출력하고 1로 종료한다.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.checks.router_rules import (  # noqa: E402 (sys.path 조정 후에 import해야 한다)
    ALL_RULES,
    DEFAULT_RULES,
    check_directory,
    check_file,
)

# Windows 기본 콘솔 코드페이지(cp949/gbk 등)에서 한글 print가 UnicodeEncodeError로 죽는 것을 방지
for _stream in (sys.stdout, sys.stderr):
    _reconfigure = getattr(_stream, "reconfigure", None)
    if _reconfigure is not None:
        _reconfigure(encoding="utf-8")

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TARGET = REPO_ROOT / "src" / "api" / "routers"

__all__ = ["ALL_RULES", "DEFAULT_RULES", "check_directory", "check_file", "main"]


def _parse_argv(argv: list[str]) -> tuple[tuple[str, ...], list[Path]]:
    rules: list[str] = []
    targets: list[Path] = []
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--all-rules":
            rules = list(ALL_RULES)
        elif arg == "--rule":
            index += 1
            rules.append(argv[index])
        elif arg.startswith("--rule="):
            rules.append(arg.split("=", 1)[1])
        else:
            targets.append(Path(arg))
        index += 1

    unknown = [rule for rule in rules if rule not in ALL_RULES]
    if unknown:
        raise SystemExit(
            f"알 수 없는 규칙: {', '.join(unknown)} (가능한 값: {', '.join(ALL_RULES)})"
        )
    return (tuple(rules) if rules else DEFAULT_RULES), (targets or [DEFAULT_TARGET])


def main(argv: list[str]) -> int:
    rules, targets = _parse_argv(argv)
    all_violations: list[str] = []
    for target in targets:
        if target.is_dir():
            all_violations.extend(check_directory(target, rules=rules))
        elif target.is_file():
            all_violations.extend(check_file(target, rules=rules))
        else:
            print(f"[check_router_schema_separation] 경고: {target} 없음 — 건너뜀", file=sys.stderr)

    if all_violations:
        print("[check_router_schema_separation] 위반 발견:", file=sys.stderr)
        for violation in all_violations:
            print(f"  - {violation}", file=sys.stderr)
        return 1

    print(f"[check_router_schema_separation] 위반 없음(검사한 규칙: {', '.join(rules)}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
