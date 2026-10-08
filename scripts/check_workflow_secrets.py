"""워크플로가 참조하는 저장소 비밀값이 허용된 것뿐인지 검사하는 CLI.

판정 기준과 허용 목록은 `scripts/checks/workflow_secrets.py`가 소유한다. 위반이 있으면 stderr에
출력하고 1로 종료한다. **네트워크가 필요하지 않다** — 워크플로 파일만 읽으므로 어디서나 돈다.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.checks.workflow_secrets import find_violations  # noqa: E402
from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()


def main() -> int:
    violations = find_violations(Path(__file__).resolve().parents[1])
    if not violations:
        print("[check_workflow_secrets] 위반 없음")
        return 0
    print(f"[check_workflow_secrets] 위반 {len(violations)}건 발견:", file=sys.stderr)
    for violation in violations:
        print(f"  - {violation}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
