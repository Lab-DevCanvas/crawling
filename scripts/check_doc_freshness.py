"""문서 신선도 검사 CLI 진입점.

역할/범위: 규칙 구현은 `scripts/checks/doc_freshness.py`에 있고, 이 파일은 종료 코드만 담당한다 —
검사 목록 전체는 `docs/ci-cd.md` 참고.

실행법:
    python scripts/check_doc_freshness.py

비교 기준(`origin/main` 등)을 찾지 못하면 **사유를 적고 통과**한다. 얕게 받은 저장소에서는 알 수
없는 것이고, 알 수 없을 때 위반을 만들면 사람이 할 수 있는 일이 없다.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.checks.doc_freshness import (  # noqa: E402 (sys.path 조정 후에 import해야 한다)
    check_repo,
    find_base,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    base = find_base(REPO_ROOT)
    if not base:
        print(
            "[check_doc_freshness] 비교 기준을 찾지 못해 아무것도 보지 않았다 — "
            "전체 이력을 받은 저장소에서 돌려야 한다(CI는 fetch-depth: 0)."
        )
        return 0

    violations = check_repo(REPO_ROOT)
    if violations:
        print(f"[check_doc_freshness] 위반 {len(violations)}건 발견:", file=sys.stderr)
        for violation in violations:
            print(f"  - {violation}", file=sys.stderr)
        return 1

    print(f"[check_doc_freshness] 위반 없음 (기준: {base}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
