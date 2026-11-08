"""회차 결과 하나를 기준선 자리로 승격한다.

실행:
    python scripts/promote_evaluation_baseline.py --pipeline collection --run <회차.json>

## 왜 전용 스크립트이고 왜 커밋된 파일인가

승격은 **의도적인 한 동작**이다. 기준선이 커밋된 파일이므로, 승격은 작성자와 커밋 메시지를 가진
검토 가능한 차이로 남는다 — "사람이 기준선을 옮겼다"는 사실이 파생된 정보가 아니라 검토할
대상이 되는 것이 기준선을 파일로 둔 이유 전부다. 그래서 손으로 고치는 자리가 아니며, 이
스크립트도 파일을 쓸 뿐 커밋하지 않는다. 커밋은 사람이 한다.

## 거절하는 경우 (종료 코드 1)

- 회차의 파이프라인이 `--pipeline`과 다르다: 다른 파이프라인의 숫자가 기준선이 된다.
- 문서 판이 다르다: 판이 다른 문서의 열은 뜻이 다를 수 있어 옮기면 비교가 어긋난다.
- 측정한 커밋이 `unknown`이다: 어느 코드에서 나온 숫자인지 모르는 기준선은 나중에 그것이
  고장난 상태에서 얼어붙은 것인지 가릴 수 없다. 회차 결과는 커밋을 몰라도 쓸 수 있지만
  기준선은 아니다.
- 회차가 실패했다: 덮개가 비었거나 지표가 빠진 회차를 기준으로 삼으면 망가진 상태가 정상이
  된다.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from src.core.services.evaluation.gate import Status  # noqa: E402
from src.core.services.evaluation.records import DOCUMENT_VERSION, baseline_document  # noqa: E402

DEFAULT_BASELINE = CRAWLING_ROOT / "evaluation" / "baseline"


def _refusal(run: dict[str, Any], pipeline: str) -> str | None:
    """승격을 거절할 사유. 없으면 None."""
    if run.get("pipeline") != pipeline:
        return f"회차의 파이프라인이 {run.get('pipeline')!r}이라 {pipeline!r}의 기준선이 될 수 없다"
    if run.get("document_version") != DOCUMENT_VERSION:
        return (
            f"문서 판이 {run.get('document_version')!r}이다 — 이 스크립트는 판 "
            f"{DOCUMENT_VERSION}만 옮긴다"
        )
    if run.get("commit") in (None, "unknown"):
        return "측정한 커밋을 알 수 없다 — 어느 코드에서 나온 숫자인지 모르는 기준선은 쓰지 않는다"
    if run.get("status") == Status.FAIL:
        return "실패한 회차는 기준선이 될 수 없다 — 망가진 상태가 정상으로 얼어붙는다"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pipeline", required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--baseline-dir", type=Path, default=DEFAULT_BASELINE)
    args = parser.parse_args(argv)

    try:
        run = json.loads(args.run.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"[promote_evaluation_baseline] 회차 문서를 읽을 수 없다: {exc!r}", file=sys.stderr)
        return 1
    reason = _refusal(run, args.pipeline) if isinstance(run, dict) else "회차 문서가 객체가 아니다"
    if reason:
        print(f"[promote_evaluation_baseline] 승격하지 않았다: {reason}", file=sys.stderr)
        return 1

    args.baseline_dir.mkdir(parents=True, exist_ok=True)
    destination = args.baseline_dir / f"{args.pipeline}.json"
    destination.write_text(
        json.dumps(baseline_document(run), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"[promote_evaluation_baseline] {destination}에 기준선을 썼다 — 검토 후 커밋할 것")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
