"""
제품 분석 이벤트 선언 검사 CLI 진입점.

역할/범위: 규칙 구현은 `scripts/checks/product_events.py`에 있고, 이 파일은 출력과 종료 코드만
담당한다. CI(`.github/workflows/ci.yml`)와 pre-commit에 배선돼 있다 — 검사 목록 전체는
`docs/ci-cd.md` 참고.

실행법:
    python scripts/check_product_events.py

위반이 있으면 stderr에 출력하고 1로 종료한다.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.checks.product_events import check_repo  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    violations = check_repo(REPO_ROOT)
    if violations:
        print(f"[check_product_events] 위반 {len(violations)}건 발견:", file=sys.stderr)
        for violation in violations:
            print(f"  - {violation}", file=sys.stderr)
        return 1
    print("[check_product_events] 위반 없음.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
