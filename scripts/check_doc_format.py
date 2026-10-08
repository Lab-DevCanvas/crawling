"""
문서 헤더·이력 로그 서식 검사 CLI.

실행법:
    cd <저장소 루트>
    python scripts/check_doc_format.py

검사 규칙과 대상 범위는 `scripts/checks/doc_format.py`가 소유한다 — 이 파일은 저장소 전체를
훑어 결과를 출력하고 종료 코드를 정하는 얇은 진입점이다(다른 `scripts/check_*.py`와 같은 관례).

종료 코드: 위반이 있으면 1, 없으면 0.
"""

import subprocess
import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.checks.doc_format import check_repo  # noqa: E402 (sys.path 조정 후에 import)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")

    tracked = subprocess.run(
        ["git", "ls-files"], cwd=CRAWLING_ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()

    violations = check_repo(CRAWLING_ROOT, tracked)
    if violations:
        print(f"[check_doc_format] 위반 {len(violations)}건 발견:", file=sys.stderr)
        for violation in violations:
            print(f"  - {violation}", file=sys.stderr)
        return 1

    print("[check_doc_format] 위반 없음.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
