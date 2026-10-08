"""지금 환경에서 **어느 기능이 켜졌고 무엇이 왜 꺼졌는지** 한 화면에 보여주는 CLI.

왜 필요한가: 설정값이 없으면 예외가 아니라 그 기능만 조용히 꺼진다. 배포는 성공하고 로그도
깨끗한데 특정 경로만 돌지 않는 상태가 되고, 그걸 알아채려면 그 기능을 직접 호출해 봐야 한다.
실제로 AI 검색이 그렇게 꺼진 채 배포돼 있었다.

기능과 그 조건의 단일 출처는 `src/shared/config/readiness.py`다 — 이 파일은 그 판정을 사람이
읽을 모양으로 찍기만 한다.

종료 코드: 값을 빠뜨려 꺼진 기능이 있으면 1, 그 외에는 0. **스위치로 끈 것은 실패가 아니다** —
의도된 상태와 빠뜨린 상태를 같은 실패로 묶으면, 일부러 끈 기능 때문에 늘 빨간불이 된다.

사용법:
    python scripts/check_env_readiness.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.console import force_utf8_output  # noqa: E402
from src.shared.config import get_settings  # noqa: E402
from src.shared.config.readiness import FeatureState, describe  # noqa: E402

force_utf8_output()

_MARK = {
    FeatureState.READY: "켜짐",
    FeatureState.OFF_BY_SWITCH: "꺼짐(스위치)",
    FeatureState.MISSING_VALUES: "꺼짐(값 없음)",
}


def main() -> int:
    statuses = describe(get_settings())
    width = max(len(status.feature.name) for status in statuses)

    print("[check_env_readiness] 기능별 준비 상태")
    for status in statuses:
        print(f"  {status.feature.name:<{width}}  {_MARK[status.state]}")
        if status.state is FeatureState.MISSING_VALUES:
            keys = ", ".join(key.upper() for key in status.missing)
            print(f"      비어 있는 값: {keys}")
            print(f"      그래서: {status.feature.when_absent}")

    incomplete = [s for s in statuses if s.state is FeatureState.MISSING_VALUES]
    if not incomplete:
        print("  — 값을 빠뜨려 꺼진 기능 없음")
        return 0

    print(
        f"\n값을 빠뜨려 꺼진 기능 {len(incomplete)}개. "
        f"의도한 것이면 그 기능의 스위치를 끄고, 아니면 비밀값 저장소에 값을 넣을 것.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
