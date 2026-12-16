"""기존 공고의 빈 기관·지역·혜택·분류·지원 정보·자격조건을 저장된 원본으로 채운다.

실행법:
    python scripts/backfill_structured_fields.py                      # 전체 소스 미리보기(저장 안 함)
    python scripts/backfill_structured_fields.py --source bokjiro --limit 20 --apply
    python scripts/backfill_structured_fields.py --apply              # 전체 소스 적용

로직 위치: src/core/services/collection/structured_backfill.py.
이미 있는 값은 바꾸지 않으므로 여러 번 실행해도 된다. --after로 ID 순서의 다음 묶음을 진행한다.
종료 코드: 실패하거나 충돌한 문서가 있으면 1, 없으면 0.
"""

import argparse
import json
import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402
from scripts.env_file import load_env_file  # noqa: E402
from src.core.services.collection.schema_mapping import SOURCE_NORMALIZERS  # noqa: E402
from src.core.services.collection.structured_backfill import (  # noqa: E402
    backfill_structured_fields,
)
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.repositories.activity_repository import ActivityRepository  # noqa: E402
from src.infra.repositories.raw_repository import RawRepository  # noqa: E402

#: 상한을 주지 않았을 때 한 소스에서 읽는 수. 한 소스의 원본 전체보다 크다.
_ALL = 1_000_000


def main(argv: list[str] | None = None) -> int:
    force_utf8_output()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=sorted(SOURCE_NORMALIZERS))
    parser.add_argument("--apply", action="store_true", help="지정해야만 저장한다")
    parser.add_argument("--after", default="")
    parser.add_argument("--limit", type=int, default=_ALL)
    args = parser.parse_args(argv)
    if args.limit < 1:
        parser.error("limit은 양수여야 한다")
    load_env_file()
    db = get_batch_db()
    activities = ActivityRepository(db)
    broken = 0
    for source in [args.source] if args.source else sorted(SOURCE_NORMALIZERS):
        raw = RawRepository(db, source, ensure_indexes=False)
        result = backfill_structured_fields(
            source,
            raw.detail_candidates(after=args.after, limit=args.limit),
            activities,
            dry_run=not args.apply,
            report=lambda row: print(json.dumps(row, ensure_ascii=False)),
        )
        print(json.dumps(result, ensure_ascii=False), flush=True)
        broken += result.get("failed", 0) + result.get("conflict", 0)
    return 1 if broken else 0


if __name__ == "__main__":
    raise SystemExit(main())
