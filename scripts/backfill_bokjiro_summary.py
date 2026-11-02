"""
복지로 공통 문서의 비어 있는 summary를 원본의 목록 요약으로 채운다.

실행법:
    python scripts/backfill_bokjiro_summary.py --dry-run   # 채울 건수만 본다
    python scripts/backfill_bokjiro_summary.py             # 채운다

로직 위치: `src/infra/repositories/activity_repository.py`의 `fill_missing_summaries()`,
`src/infra/repositories/raw_repository.py`의 `field_by_native_id()`.

왜 필요한가: 상세 수집이 실패한 회차가 summary를 null로 덮어 둔 문서가 남아 있다. 지금은 summary를 목록
요약에서 채우지만, 받은 지 오래된 순으로 갱신되므로 기존 문서에 차례가 오기까지 며칠이 걸린다. 그동안
제목만 보이지 않도록 한 번 채운다.

`summary`가 비어 있는 문서의 `summary` 필드만 쓰므로 여러 번 돌려도 결과가 같다. 정기 작업이 아니다.
"""

import argparse
import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from dotenv import load_dotenv  # noqa: E402

load_dotenv(CRAWLING_ROOT / ".env")

from src.infra.db import get_batch_db  # noqa: E402
from src.infra.repositories.activity_repository import ActivityRepository  # noqa: E402
from src.infra.repositories.raw_repository import RawRepository  # noqa: E402

SOURCE = "bokjiro"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="쓰지 않고 채울 건수만 출력한다")
    args = parser.parse_args(argv)

    db = get_batch_db()
    summaries = RawRepository(db, SOURCE, ensure_indexes=False).field_by_native_id("summary")
    filled = ActivityRepository(db).fill_missing_summaries(SOURCE, summaries, dry_run=args.dry_run)
    action = "채울 수 있다" if args.dry_run else "채웠다"
    print(f"[backfill_bokjiro_summary] {filled}건 {action}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
