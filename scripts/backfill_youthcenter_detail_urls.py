"""청년센터 기존 정책의 **원문 주소**를 정책번호로 채우고, 원문 자리에 있던 신청 사이트
주소를 신청 자리로 옮긴다.

실행법:
    python scripts/backfill_youthcenter_detail_urls.py --dry-run
    python scripts/backfill_youthcenter_detail_urls.py

왜 필요한가: 매핑이 `apply_url`(신청 사이트)을 원문 자리에 넣고 있었다 — 보통 다른 기관의
홈페이지여서 누르면 정책이 아니라 첫 화면이 열렸다. 매핑은 고쳤지만 이미 저장된 문서는 그
소재가 다시 수집될 때까지 옛 값을 들고 있고, **마감된 정책은 다시 올라오지 않는다.**

바깥을 전혀 부르지 않는다. 주소는 정책번호에서 만들어지므로 조회할 것이 없다.

로직 위치: `src/infra/repositories/activity_repository.py`의
`move_detail_url_to_application_url()`, 주소 규칙은
`src/core/services/collection/schema_mapping.py`의 `youthcenter_detail_url()`.
"""

import argparse
import json
import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402
from scripts.env_file import load_env_file  # noqa: E402
from src.core.services.collection.schema_mapping import (  # noqa: E402
    youthcenter_detail_url,
)
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.repositories.activity_repository import ActivityRepository  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    force_utf8_output()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run", action="store_true", help="무엇이 바뀔지만 세고 DB에는 쓰지 않는다"
    )
    args = parser.parse_args(argv)
    load_env_file()
    result = ActivityRepository(get_batch_db()).move_detail_url_to_application_url(
        "youthcenter", youthcenter_detail_url, dry_run=args.dry_run
    )
    print(json.dumps({**result, "dry_run": args.dry_run}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
