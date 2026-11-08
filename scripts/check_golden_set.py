"""
정답집 자리 규칙 검사 CLI 진입점.

역할/범위: 규칙 구현은 `scripts/checks/golden_set.py`에 있고, 이 파일은 종료 코드만 담당한다.
검사 목록 전체는 `docs/ci-cd.md` 참고.

실행법:
    python scripts/check_golden_set.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.checks.golden_set import check_repo  # noqa: E402
from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()


def main() -> int:
    violations = check_repo(Path(__file__).resolve().parents[1])
    if not violations:
        print("[check_golden_set] 위반 없음")
        return 0
    print(f"[check_golden_set] 위반 {len(violations)}건 발견:", file=sys.stderr)
    for violation in violations:
        print(f"  - {violation}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
