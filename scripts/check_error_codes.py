"""
예외 코드 규칙 검사 CLI.

실행법:
    cd <저장소 루트>
    python scripts/check_error_codes.py

검사 규칙과 그 근거는 `scripts/checks/error_codes.py`가 소유한다 — 이 파일은 `src/`를 훑어 결과를
출력하고 종료 코드를 정하는 얇은 진입점이다(다른 `scripts/check_*.py`와 같은 관례).

종료 코드: 위반이 있으면 1, 없으면 0.
"""

import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.checks.error_codes import (  # noqa: E402 (sys.path 조정 후에 import)
    check_repo,
    code_count,
)

#: 계층의 뿌리. 여기서는 `AppError`가 `Exception`을 상속하는 것이 정상이다.
_BASE_MODULE = "src/shared/errors/base.py"


def main() -> int:
    sources = {
        path.relative_to(CRAWLING_ROOT).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted((CRAWLING_ROOT / "src").rglob("*.py"))
    }

    violations = check_repo(sources, _BASE_MODULE)
    if violations:
        print(f"[check_error_codes] 위반 {len(violations)}건 발견:", file=sys.stderr)
        for violation in violations:
            print(f"  - {violation}", file=sys.stderr)
        return 1

    print(f"[check_error_codes] 위반 없음 — 예외 code {code_count(sources)}개가 서로 다르다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
