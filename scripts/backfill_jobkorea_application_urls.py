"""잡코리아 기존 공고의 홈페이지 지원 URL을 보충한다.

실행법:
    python scripts/backfill_jobkorea_application_urls.py --dry-run --limit 20
    python scripts/backfill_jobkorea_application_urls.py --limit 100

로직 위치: src/core/services/collection/application_url_backfill.py.
기본은 마감일이 지나지 않았거나 미상인 원본이다. --include-expired로 마감 공고도 포함한다.
항목별 JSON 출력과 요약을 남기며 실패가 있으면 종료 코드 1이다. --after로 ID 순서를 이어간다.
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
from src.collectors.job.jobkorea.client import (  # noqa: E402
    DETAIL_URL_TEMPLATE,
    fetch_detail_raw,
)
from src.collectors.job.jobkorea.parser import extract_application_url  # noqa: E402
from src.collectors.period import today_kst  # noqa: E402
from src.core.services.collection.application_url_backfill import (  # noqa: E402
    backfill_application_urls,
)
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.repositories.activity_repository import ActivityRepository  # noqa: E402
from src.infra.repositories.raw_repository import RawRepository  # noqa: E402


def fetch_application_url(native_id: str) -> str | None:
    """공고 ID로 원천 주소를 구성해 저장된 임의 URL을 요청하지 않는다."""
    if not native_id.isascii() or not native_id.isdigit():
        raise ValueError("잡코리아 공고 ID 형식 오류")
    return extract_application_url(
        fetch_detail_raw(DETAIL_URL_TEMPLATE.format(native_id=native_id)),
        job_id=native_id,
    )


def main(argv: list[str] | None = None) -> int:
    force_utf8_output()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run", action="store_true", help="조회·추출만 하고 DB에는 쓰지 않는다"
    )
    parser.add_argument("--include-expired", action="store_true")
    parser.add_argument("--limit", type=int, default=100, help="원본 확인 건수 상한")
    parser.add_argument("--delay", type=float, default=1.0, help="상세 요청 사이 대기 초")
    parser.add_argument("--after", default="", help="직전 요약의 after ID 다음부터 확인")
    args = parser.parse_args(argv)
    if args.limit < 1 or not math.isfinite(args.delay) or args.delay < 0:
        parser.error("limit은 양수, delay는 유한한 0 이상의 값이어야 한다")
    load_env_file()
    db = get_batch_db()
    result = backfill_application_urls(
        RawRepository(db, "jobkorea", ensure_indexes=False),
        ActivityRepository(db),
        fetch_application_url,
        source="jobkorea",
        today=today_kst().isoformat(),
        include_expired=args.include_expired,
        after=args.after,
        limit=args.limit,
        delay=args.delay,
        dry_run=args.dry_run,
        report=lambda row: print(json.dumps(row, ensure_ascii=False)),
    )
    print(json.dumps(result, ensure_ascii=False))
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
