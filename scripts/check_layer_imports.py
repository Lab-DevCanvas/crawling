"""
레이어 간 import 방향 검사 CLI 진입점.

역할/범위: 규칙표와 구현은 `scripts/checks/layer_imports.py`에 있고, 이 파일은 종료 코드만
담당한다. CI와 pre-commit이 매번 이 스크립트를 돌린다 — `docs/ci-cd.md` 참고.

실행법:
    python scripts/check_layer_imports.py

위반이 있으면 stderr에 출력하고 1로 종료한다.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.checks.layer_imports import check_repo  # noqa: E402 (sys.path 조정 후 import)

# Windows 기본 콘솔 코드페이지에서 한글 print가 UnicodeEncodeError로 죽는 것을 방지
for _stream in (sys.stdout, sys.stderr):
    _reconfigure = getattr(_stream, "reconfigure", None)
    if _reconfigure is not None:
        _reconfigure(encoding="utf-8")

REPO_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    violations = check_repo(REPO_ROOT)

    if violations:
        print(f"[check_layer_imports] 위반 {len(violations)}건 발견:", file=sys.stderr)
        for violation in violations:
            print(f"  - {violation}", file=sys.stderr)
        return 1

    print("[check_layer_imports] 위반 없음.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
