"""지금 환경에서 **어느 기능이 켜졌고 무엇이 왜 꺼졌는지** 보여주는 CLI.

왜 필요한가: 설정값이 없으면 예외가 아니라 그 기능만 조용히 꺼진다. 배포는 성공하고 로그도
깨끗한데 특정 경로만 돌지 않는 상태가 되고, 그걸 알아채려면 그 기능을 직접 호출해 봐야 한다.
실제로 AI 검색이 그렇게 꺼진 채 배포돼 있었다.

판정은 `src/shared/config/readiness.py`가, 출력과 실패 기준은 `scripts/checks/env_readiness.py`가
소유한다. 값을 빠뜨려 꺼진 기능이 있으면 1로 종료한다 — 스위치로 끈 것은 실패가 아니다.

값을 빠뜨려 꺼진 기능이 하나라도 있으면 1로 끝난다. **기능 하나만 보고 싶으면** 그 이름을
넘긴다 — 그러면 그 기능만 보고 나머지는 보고에서 표시만 한다.

사용법:
    python scripts/check_env_readiness.py                 # 전부 본다
    python scripts/check_env_readiness.py --feature "데이터 정제 배치"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.checks.env_readiness import evaluate  # noqa: E402
from scripts.console import force_utf8_output  # noqa: E402
from src.shared.config import get_settings  # noqa: E402
from src.shared.config.readiness import FEATURES  # noqa: E402

#: 값을 읽는 자리. 설정이 어디서 값을 받는지는 `src/shared/config/settings.py`가 소유한다 —
#: 여기서는 **보고에 적기 위해** 그 경로를 다시 말할 뿐이다.
_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"

force_utf8_output()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    # **왜 한 기능만 보는 수단이 필요한가**: 이 CLI를 관문으로 쓰는 쪽이 있다(정제 DAG의 첫
    # 작업). 전부를 보는 판정을 그 자리에 쓰면 **정제와 무관한 기능이 꺼져 있어도 정제가 막힌다**
    # — 실제로 그랬다. 알림 주소를 넣지 않은 것은 지금의 정상인데 그 때문에 정제가 영원히 돌지
    # 않는 상태였다.
    parser.add_argument("--feature", default="", help="이 기능만 판정한다")
    args = parser.parse_args(argv)

    lines, incomplete = evaluate(get_settings())

    # **어디를 보고 말하는지 밝힌다.** 이 판정은 이 프로세스의 환경변수와 저장소 `.env`만
    # 읽는다 — 비밀값 저장소를 들여다보지 않는다. 그 사실을 적지 않으면 자기 기계에서
    # 돌린 사람이 "값 없음"을 **서버의 사실로** 읽는다. 서버에는 배포가 값을 넣어 주므로
    # 같은 명령이 거기서는 다른 답을 낸다(그래서 `scripts/gcp_deploy.sh`가 서버에서 이것을
    # 한 번 더 돌린다). 값이 저장소에 실제로 있는지는 `check_infisical_parity`가 본다.
    print("[check_env_readiness] 기능별 준비 상태")
    print(f"  (본 곳: 이 프로세스의 환경변수와 {_ENV_FILE} — 비밀값 저장소는 보지 않는다)")
    for line in lines:
        print(line)

    wanted = args.feature.strip()
    if wanted:
        if wanted not in {feature.name for feature in FEATURES}:
            print(
                f"\n그런 기능이 없다: {wanted} — 쓸 수 있는 이름: "
                f"{', '.join(feature.name for feature in FEATURES)}",
                file=sys.stderr,
            )
            return 2
        # **이름끼리** 비교한다. `incomplete`는 `FeatureStatus` 목록이라, 이름 문자열을 그
        # 목록과 견주면 **어떤 입력에도 거짓**이 되어 이 관문이 아무것도 막지 않는다 — 실제로
        # 그랬고, 그래서 공급자 키가 없어도 정제 DAG의 준비 확인이 통과했다.
        if wanted in {status.feature.name for status in incomplete}:
            print(
                f"\n'{wanted}'가 값을 빠뜨려 꺼져 있다. "
                "의도한 것이면 그 기능의 스위치를 끄고, 아니면 비밀값 저장소에 값을 넣을 것.",
                file=sys.stderr,
            )
            return 1
        print(f"  — '{wanted}'는 준비됨(다른 기능의 상태는 판정하지 않았다)")
        return 0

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
