"""오케스트레이터 재시도·상한 정책 검사 CLI.

실행법:
    cd <저장소 루트>
    python scripts/check_retry_policy.py

규칙 본문은 `scripts/checks/retry_policy.py`가 소유한다 — 이 파일은 저장소를 훑어 결과를
출력하고 종료 코드를 정하는 얇은 진입점이다(다른 `scripts/check_*.py`와 같은 관례).

종료 코드: 위반이 있으면 1, 없으면 0.
"""

import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.checks.retry_policy import check_repo  # noqa: E402


def main() -> int:
    violations = check_repo(CRAWLING_ROOT)
    if violations:
        # stdout에만 찍으면 CI 로그에서 정상 출력에 묻힌다 — 위반 내용 자체가 stderr로 가야 한다.
        print(f"[check_retry_policy] 위반 {len(violations)}건 발견:", file=sys.stderr)
        for violation in violations:
            print(f"  - {violation}", file=sys.stderr)
        return 1

    print("[check_retry_policy] 위반 없음.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
