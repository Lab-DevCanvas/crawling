"""
프로필 최소수집 검사 CLI 진입점.

역할/범위: 규칙 구현은 `scripts/checks/profile_minimization.py`에 있고, 이 파일은 인자 파싱과 종료
코드만 담당한다. CI(`.github/workflows/ci.yml`)와 pre-commit에 배선돼 있다 — 검사 목록 전체는
`docs/ci-cd.md` 참고.

실행법:
    python scripts/check_profile_minimization.py [디렉터리...]

디렉터리를 생략하면 `profile_minimization.DEFAULT_ROOTS`를 검사한다. 위반이 있으면 stderr에 출력하고
1로 종료한다.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.checks.profile_minimization import (  # noqa: E402 (sys.path 조정 후에 import해야 한다)
    DEFAULT_ROOTS,
    FragmentsUnavailable,
    check_repo,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str]) -> int:
    roots = tuple(argv) if argv else DEFAULT_ROOTS
    try:
        violations = check_repo(REPO_ROOT, roots=roots)
    except FragmentsUnavailable as error:
        # 금지 목록을 읽을 수 없는 것 자체가 위반이다. 트레이스백으로 터지게 두면 다른
        # 검사기와 모양이 달라 읽는 사람이 "검사기가 고장났다"로 읽고, 고칠 곳을 찾지 못한다.
        violations = [str(error)]

    if violations:
        print(f"[check_profile_minimization] 위반 {len(violations)}건 발견:", file=sys.stderr)
        for violation in violations:
            print(f"  - {violation}", file=sys.stderr)
        return 1

    print("[check_profile_minimization] 위반 없음.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
