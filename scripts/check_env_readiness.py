"""지금 환경에서 **어느 기능이 켜졌고 무엇이 왜 꺼졌는지** 보여주는 CLI.

왜 필요한가: 설정값이 없으면 예외가 아니라 그 기능만 조용히 꺼진다. 배포는 성공하고 로그도
깨끗한데 특정 경로만 돌지 않는 상태가 되고, 그걸 알아채려면 그 기능을 직접 호출해 봐야 한다.
실제로 AI 검색이 그렇게 꺼진 채 배포돼 있었다.

판정은 `src/shared/config/readiness.py`가, 출력과 실패 기준은 `scripts/checks/env_readiness.py`가
소유한다. 값을 빠뜨려 꺼진 기능이 있으면 1로 종료한다 — 스위치로 끈 것은 실패가 아니다.

사용법:
    python scripts/check_env_readiness.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.checks.env_readiness import evaluate  # noqa: E402
from scripts.console import force_utf8_output  # noqa: E402
from src.shared.config import get_settings  # noqa: E402

force_utf8_output()


def main() -> int:
    lines, incomplete = evaluate(get_settings())

    print("[check_env_readiness] 기능별 준비 상태")
    for line in lines:
        print(line)

    if not incomplete:
        print("  — 값을 빠뜨려 꺼진 기능 없음")
        return 0

    print(
        f"\n값을 빠뜨려 꺼진 기능 {len(incomplete)}개. "
        "의도한 것이면 그 기능의 스위치를 끄고, 아니면 비밀값 저장소에 값을 넣을 것.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
