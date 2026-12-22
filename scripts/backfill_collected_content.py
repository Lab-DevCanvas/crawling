"""기존 공고의 원문 본문·조건과 미상 기간을 보충한다.

실행법: python scripts/backfill_collected_content.py --source jobkorea --dry-run --limit 20
활동 조건만 보충: python scripts/backfill_collected_content.py --activity-only --source all --limit 100
이 모드는 공통 문서 안의 본문과 공개 조건만 읽는다. 외부 사이트를 방문하지 않는다.
로직 위치: src/core/services/collection/collected_content_backfill.py.
잡코리아·링커리어 대외활동은 누락 상세를 재조회하고, 다른 소스는 저장된 raw를 사용한다.
--apply를 지정한 경우에만 저장한다. --after로 ID 순서의 다음 묶음을 진행한다.
"""

import argparse
import json
import math
import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402
from scripts.env_file import load_env_file  # noqa: E402
from src.collectors.activity.linkareer.linkareer_activity import (  # noqa: E402
    LinkareerActivityCollector,
)
from src.collectors.job.jobkorea.classification import ClassificationTable  # noqa: E402
from src.collectors.job.jobkorea.client import DETAIL_URL_TEMPLATE  # noqa: E402
from src.collectors.job.jobkorea.collector import fetch_detail  # noqa: E402
from src.core.services.collection.collected_content import SOURCE_CONTENT_FIELDS  # noqa: E402
from src.core.services.collection.collected_content_backfill import (  # noqa: E402
    backfill_collected_content,
)
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.repositories.activity_repository import ActivityRepository  # noqa: E402
from src.infra.repositories.raw_repository import RawRepository  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    force_utf8_output()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=[*sorted(SOURCE_CONTENT_FIELDS), "all"], required=True)
    parser.add_argument("--activity-only", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    parser.add_argument("--after", default="")
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--delay", type=float, default=1.0)
    args = parser.parse_args(argv)
    if args.limit < 1 or not math.isfinite(args.delay) or args.delay < 0:
        parser.error("limit은 양수, delay는 유한한 0 이상이어야 한다")
    if args.source == "all" and (not args.activity_only or args.after):
        parser.error("all은 --activity-only와 함께 --after 없이 실행한다")
    load_env_file()
    db = get_batch_db()
    if args.activity_only:
        stats = ActivityRepository(db).backfill_activity_fields(
            args.source, after=args.after, limit=args.limit, dry_run=not args.apply
        )
        print(json.dumps(stats, ensure_ascii=False))
        return 1 if stats.get("conflict") else 0
    table = ClassificationTable()
    linkareer = LinkareerActivityCollector()

    def refresh(native_id: str) -> dict:
        if not native_id.isascii() or not native_id.isdigit():
            raise ValueError("공고 ID 형식 오류")
        if args.source == "jobkorea":
            return fetch_detail(DETAIL_URL_TEMPLATE.format(native_id=native_id), table)
        return linkareer._parse_detail(linkareer._fetch_detail_raw(native_id), native_id)

    result = backfill_collected_content(
        args.source,
        RawRepository(db, args.source, ensure_indexes=False),
        ActivityRepository(db),
        refresh if args.source in ("jobkorea", "linkareer_activity") else None,
        after=args.after,
        limit=args.limit,
        delay=args.delay,
        dry_run=not args.apply,
        report=lambda row: print(json.dumps(row, ensure_ascii=False)),
    )
    print(json.dumps(result, ensure_ascii=False))
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
