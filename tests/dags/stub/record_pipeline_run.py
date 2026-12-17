"""
연기 이력 기록 — 저장소에 붙지 않고 받은 요약만 되뇐다.

역할/범위: 회차 연기 테스트가 쓰는 가짜 기록 진입점이다. 요약을 **읽을 수 있는 모양으로
받았는지**만 확인하고, 읽을 수 없으면 진짜 진입점과 같은 종료 코드로 실패한다.

실행:
    python scripts/record_pipeline_run.py --encoded <압축해 base64로 바꾼 요약 JSON>

환경으로 바꾸는 것:
    STUB_RECORD_FAILS   비어 있지 않으면 저장 실패(종료 코드 1)로 끝낸다
"""

import base64
import json
import os
import sys
import zlib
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

#: 요약을 읽을 수 없을 때의 종료 코드 — 진짜 진입점과 같아야 한다. 저장 실패(1)와 가른다.
MALFORMED_EXIT = 2


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] != "--encoded":
        print("[stub] `--encoded`와 부호화한 요약 하나를 인자로 받는다", file=sys.stderr)
        return MALFORMED_EXIT
    try:
        summary = json.loads(zlib.decompress(base64.b64decode(sys.argv[2])))
    except (ValueError, zlib.error) as exc:
        print(f"[stub] 요약을 읽을 수 없다: {exc}", file=sys.stderr)
        return MALFORMED_EXIT
    sources = summary.get("sources")
    if not isinstance(sources, list) or not sources:
        print("[stub] 요약에 소스별 결과가 없다", file=sys.stderr)
        return MALFORMED_EXIT
    if os.environ.get("STUB_RECORD_FAILS", "").strip():
        print("[stub] 저장 실패하도록 지정됨", file=sys.stderr)
        return 1
    print(f"[stub] 소스별 이력 {len(sources)}건 기록")
    return 0


if __name__ == "__main__":
    sys.exit(main())
