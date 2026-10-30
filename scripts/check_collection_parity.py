"""지금 쓰는 수집 경로와 DAG 경로가 같은 것을 실행하는지 검사하는 CLI.

판정 기준과 그 이유는 `scripts/checks/collection_parity.py`가 소유한다. 위반이 있으면 stderr에
출력하고 1로 종료한다.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.checks.collection_parity import check_repo  # noqa: E402
from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()


def main() -> int:
    violations = check_repo(Path(__file__).resolve().parents[1])
    if not violations:
        print("[check_collection_parity] 위반 없음")
        return 0
    print(f"[check_collection_parity] 위반 {len(violations)}건 발견:", file=sys.stderr)
    for violation in violations:
        print(f"  - {violation}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
