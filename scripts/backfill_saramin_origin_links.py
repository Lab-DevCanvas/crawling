"""이미 저장된 사람인 공고에 **원문 주소**(기업 자체 주소)를 뒤늦게 채운다.

실행법:
    python scripts/backfill_saramin_origin_links.py --dry-run        # 대상 건수만 본다
    python scripts/backfill_saramin_origin_links.py --limit 50       # 50건만 채운다
    python scripts/backfill_saramin_origin_links.py                  # 남은 전부를 채운다

로직 위치: `src/core/services/collection/origin_links.py`(회차),
`src/collectors/job/saramin/`(받는 쪽), `src/infra/repositories/raw_repository.py`(쓰는 쪽).

왜 필요한가: 원문 주소를 모으기 시작한 것은 2026-12-08부터다. 그전에 저장된 공고에는 그 값이
없고, 사람인 달력은 **그 날짜의 공고만** 싣기 때문에 지나간 날의 공고는 매일 도는 회차에 다시
나타나지 않는다. 그래서 한 번은 저장된 문서를 기준으로 훑는다.

공고 한 건에 요청 한 번이다. 요청 간격은 수집과 같은 정책(`src/collectors/http.py`)을 쓰므로
**한 번에 다 돌리지 않아도 된다** — `--limit`으로 나눠 돌려도 결과가 같다(이미 채운 문서는 다음
회차의 대상에서 빠진다).
"""

import argparse
import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.env_file import load_env_file  # noqa: E402
from src.collectors.job.saramin import client, parser  # noqa: E402
from src.collectors.outcome import DetailTracker  # noqa: E402
from src.core.services.collection.origin_links import backfill_origin_links  # noqa: E402
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.repositories.raw_repository import RawRepository  # noqa: E402

SOURCE = "saramin"
FIELD = "homepage_url"


def _origin_url(native_id: str) -> str | None:
    return parser.parse_homepage_url(client.fetch_detail_raw(native_id))


def main(argv: list[str] | None = None) -> int:
    load_env_file()
    arguments = argparse.ArgumentParser(description=__doc__)
    arguments.add_argument("--dry-run", action="store_true", help="쓰지 않고 대상 건수만 출력한다")
    arguments.add_argument("--limit", type=int, default=None, help="이번에 처리할 최대 건수")
    args = arguments.parse_args(argv)

    repository = RawRepository(get_batch_db(), SOURCE, ensure_indexes=False)
    targets = repository.native_ids_missing(FIELD)

    if args.dry_run:
        print(f"[backfill_saramin_origin_links] 대상 {len(targets)}건 — 요청도 {len(targets)}회다")
        return 0

    outcome = backfill_origin_links(
        targets,
        fetch_origin_url=_origin_url,
        write=lambda native_id, url: repository.set_field(native_id, FIELD, url),
        tracker=DetailTracker(SOURCE),
        limit=args.limit,
    )

    print(
        f"[backfill_saramin_origin_links] 대상 {len(targets)}건 중 {outcome.attempted}건 시도 — "
        f"채움 {outcome.filled} · 주소 없음 {outcome.absent} · 받지 못함 {len(outcome.failed)} · "
        f"미룸 {outcome.deferred}"
    )
    if outcome.failed:
        # 받지 못한 것은 다음 회차의 대상으로 남는다(필드가 여전히 비어 있다). 그 사실을
        # stderr로 내보내 자동 실행에서 눈에 띄게 한다.
        print(
            f"[backfill_saramin_origin_links] 받지 못한 {len(outcome.failed)}건은 다음 회차 대상이다: "
            f"{', '.join(outcome.failed[:10])}{' …' if len(outcome.failed) > 10 else ''}",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
