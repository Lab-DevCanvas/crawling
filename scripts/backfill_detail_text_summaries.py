"""상세 본문을 뒤늦게 받아 저장하고, 통합 문서의 **요약 자리에 그 본문을 넣는다.**

실행법:
    python scripts/backfill_detail_text_summaries.py --source linkareer --dry-run
    python scripts/backfill_detail_text_summaries.py --source linkareer --limit 200
    python scripts/backfill_detail_text_summaries.py --source allcon

왜 필요한가: 세 소스(링커리어 공모전·대외활동, 올콘)는 상세 응답을 **이미 받고 있었는데**
본문을 꺼내 쓰지 않아, 통합 문서의 "내용 요약"이 기관명·시상 내역이었다(2026-12-12 기준
9,046건 = 64.8%). 매핑과 수집기는 고쳤지만, **이미 저장된 문서는 그 공고가 다시 수집될
때까지 옛 값을 들고 있다.** 마감된 공고는 다시 올라오지 않는다.

하는 일은 둘이다. 원본에 `detail_text`가 없으면 상세를 한 번 받아 채우고(이미 있으면 받지
않는다), 그 본문을 통합 문서의 `summary`에 넣는다. 중간에 멈춰도 다시 돌리면 받지 않은
것부터 이어진다 — `--limit`으로 나눠 돌리는 것을 전제로 만들었다.

로직 위치: `src/infra/repositories/raw_repository.py`의 `native_ids_missing()`·`set_field()`,
`src/infra/repositories/activity_repository.py`의 `replace_summaries_with_bodies()`.
상세를 읽는 일은 각 수집기가 소유한다 — 이 스크립트는 그 함수를 부르기만 한다.
"""

import argparse
import json
import math
import sys
from pathlib import Path
from time import sleep

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402
from scripts.env_file import load_env_file  # noqa: E402
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.repositories.activity_repository import ActivityRepository  # noqa: E402
from src.infra.repositories.raw_repository import RawRepository  # noqa: E402

#: 소스 이름 → (수집기를 만드는 함수, 원본 ID를 담는 항목 키).
#: 수집기를 들여오는 일을 함수 안에 두는 이유: 세 수집기가 서로 다른 선택 의존성을 들여오고,
#: 하나를 돌리려고 셋을 다 불러올 이유가 없다.
_SOURCES = {
    "linkareer": (
        lambda: __import__(
            "src.collectors.contest.linkareer.linkareer", fromlist=["LinkareerCollector"]
        ).LinkareerCollector(),
        "activity_id",
    ),
    "linkareer_activity": (
        lambda: __import__(
            "src.collectors.activity.linkareer.linkareer_activity",
            fromlist=["LinkareerActivityCollector"],
        ).LinkareerActivityCollector(),
        "activity_id",
    ),
    "allcon": (
        lambda: __import__(
            "src.collectors.contest.allcon.allcon", fromlist=["AllconCollector"]
        ).AllconCollector(),
        "contest_id",
    ),
    # 사람인은 상세를 **두 주소**에서 받는다. 수집기의 `_fetch_detail`이 기업 주소와 본문을
    # 함께 돌려주므로 여기서는 그 함수를 그대로 쓰면 된다 — 본문만 따로 받는 길을 또 만들면
    # 두 곳이 갈라진다.
    "saramin": (
        lambda: __import__(
            "src.collectors.job.saramin.collector", fromlist=["SaraminCollector"]
        ).SaraminCollector(),
        "source_job_id",
    ),
}


def main(argv: list[str] | None = None) -> int:
    force_utf8_output()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, choices=sorted(_SOURCES))
    parser.add_argument(
        "--dry-run", action="store_true", help="받기·세기만 하고 DB에는 쓰지 않는다"
    )
    parser.add_argument("--limit", type=int, default=200, help="상세를 받을 공고 수 상한")
    parser.add_argument("--delay", type=float, default=1.0, help="상세 요청 사이 대기 초")
    args = parser.parse_args(argv)
    if args.limit < 1 or not math.isfinite(args.delay) or args.delay < 0:
        parser.error("limit은 양수, delay는 유한한 0 이상의 값이어야 한다")

    load_env_file()
    build_collector, id_key = _SOURCES[args.source]
    db = get_batch_db()
    raw = RawRepository(db, args.source, ensure_indexes=False)
    activities = ActivityRepository(db)

    missing = raw.native_ids_missing("detail_text")[: args.limit]
    counts = {"missing": len(missing), "fetched": 0, "failed": 0}
    if missing:
        collector = build_collector()
        for index, native_id in enumerate(missing):
            if index:
                sleep(args.delay)
            try:
                detail = collector._fetch_detail({id_key: native_id})
                body = detail.get("detail_text")
                counts["fetched"] += 1
                if not args.dry_run:
                    raw.set_field(native_id, "detail_text", body)
                    # 본문이 그림인 공고는 글자가 없고 그림 주소만 있다. 그것을 버리면
                    # "본문이 없다"와 "본문이 글자가 아니다"를 나중에 가릴 수 없다.
                    if "body_image_urls" in detail:
                        raw.set_field(
                            native_id, "body_image_urls", detail["body_image_urls"]
                        )
            except Exception as exc:
                counts["failed"] += 1
                # 예외 문자열에는 외부 주소가 섞일 수 있으므로 종류만 적는다.
                print(
                    json.dumps(
                        {"native_id": native_id, "error": type(exc).__name__},
                        ensure_ascii=False,
                    )
                )

    bodies = {
        native_id: body
        for native_id, body in raw.field_by_native_id("detail_text").items()
        if body
    }
    moved = activities.replace_summaries_with_bodies(
        args.source, bodies, dry_run=args.dry_run
    )
    print(
        json.dumps(
            {"source": args.source, **counts, "bodies": len(bodies), **moved,
             "dry_run": args.dry_run},
            ensure_ascii=False,
        )
    )
    return 1 if counts["failed"] == counts["missing"] and missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
