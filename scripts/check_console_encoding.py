"""`scripts/`의 진입점이 콘솔 출력 인코딩을 고정했는지 검사하는 CLI.

판정 기준과 그 이유는 `scripts/checks/console_encoding.py`가 소유한다. 위반이 있으면 stderr에
출력하고 1로 종료한다.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.checks.console_encoding import find_violations  # noqa: E402
from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()


def main() -> int:
    violations = find_violations(Path(__file__).resolve().parent)
    if not violations:
        print("[check_console_encoding] 위반 없음")
        return 0
    print(f"[check_console_encoding] 위반 {len(violations)}건 발견:", file=sys.stderr)
    for violation in violations:
        print(f"  - {violation}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
