"""
연기 수집기 — 아무 데도 접속하지 않고 정해진 출력만 내보낸다.

역할/범위: 회차 연기 테스트가 쓰는 가짜 수집기다. **결과값이 아니라 배선**을 확인하는 데
쓴다 — 작업이 전부 돌았는가, 매핑이 풀렸는가, 실패가 판정까지 전달되는가.

실행:
    python scripts/run_collectors.py --list       소스 이름만 출력
    python scripts/run_collectors.py <source>     그 소스를 "수집"한 것처럼 끝낸다

환경으로 바꾸는 것:
    STUB_SOURCES        쉼표로 나눈 소스 이름 목록(기본 세 개)
    STUB_FAIL_SOURCES   실패시킬 소스 이름 목록(종료 코드 1)
    STUB_EMPTY_SOURCES  0건을 가져온 것으로 둘 소스 목록(종료 코드 0)

로직을 두지 않는다 — 진짜 수집기의 **출력 모양**만 흉내낸다. 모양이 달라지면 배선이 그것을
읽지 못하므로, 이 파일이 그 계약을 함께 고정한다.
"""

import json
import os
import sys
from pathlib import Path


def _guard_root() -> Path:
    """`scripts/console.py`를 가진 디렉터리를 찾는다.

    이미지 안에서는 이 파일이 `/app/scripts/`에 놓이고, 저장소에서는 `tests/dags/stub/`에 있다.
    위로 걸어 올라가 가드가 있는 자리를 찾으면 **두 환경에서 같은 한 가지 방식**으로 동작한다 —
    환경마다 다른 경로를 적어 두면 한쪽에서만 되는 상태가 만들어진다.
    """
    for parent in Path(__file__).resolve().parents:
        if (parent / "scripts" / "console.py").is_file():
            return parent
    raise SystemExit("[stub] scripts/console.py를 찾지 못했다")


sys.path.insert(0, str(_guard_root()))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

DEFAULT_SOURCES = "alpha,beta,gamma"


def _names(variable: str, default: str = "") -> list[str]:
    raw = os.environ.get(variable, default)
    return [name.strip() for name in raw.split(",") if name.strip()]


def main() -> int:
    sources = _names("STUB_SOURCES", DEFAULT_SOURCES)
    arguments = sys.argv[1:]
    if not arguments:
        print("[stub] 소스 이름이 필요하다", file=sys.stderr)
        return 2

    if arguments[0] == "--list":
        # 진단은 **표준 오류로** 보낸다. 표준 출력은 소스 이름만 나르는 통로이고, 읽는 쪽이
        # 그 출력을 그대로 소스 이름으로 쓴다 — 진짜 수집기가 그 경계를 어겨 본 적이 있다.
        print("[stub] 연기 수집기다 — 아무 데도 접속하지 않는다", file=sys.stderr)
        for name in sources:
            print(name)
        return 0

    source = arguments[0]
    if source in _names("STUB_FAIL_SOURCES"):
        print(f"[stub] {source} 실패하도록 지정됨", file=sys.stderr)
        return 1

    collected = 0 if source in _names("STUB_EMPTY_SOURCES") else 7
    print(f"[{source}] {collected}건 수집 완료")
    print(f"[run_collectors] {source}: raw {collected}건, common {collected}건 적재 완료")
    # 기계가 읽는 결과 줄 — 진짜 진입점과 모양이 같아야 배선이 건수를 읽는다.
    print(
        "[run_collectors] result "
        + json.dumps({"source": source, "raw": collected, "common": collected})
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
