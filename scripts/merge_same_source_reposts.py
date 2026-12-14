"""**같은 소스가 같은 모집을 다시 올린 문서**를 하나로 묶는다. AI를 쓰지 않는다.

실행법:
    python scripts/merge_same_source_reposts.py --dry-run
    python scripts/merge_same_source_reposts.py --dry-run --source linkareer_activity
    python scripts/merge_same_source_reposts.py

왜 필요한가: 수집 단계의 upsert는 `(source, source_native_id)`로 중복을 막는데, 사이트가 같은
모집을 날마다 다시 올리면서 **새 원본 ID**를 붙인다 — 그러면 우리에게는 다른 공고다.
2026-12-12 운영 데이터에서 한 동아리 모집이 링커리어 대외활동 하나에서 21~26건까지 쌓여 있었다.

**지우지 않는다.** 흡수된 문서는 그대로 남고 `merged_into`가 뿌리를 가리킬 뿐이다 — 목록
조회가 기본적으로 가리고(`include_merged`로 볼 수 있다), 잘못 묶으면 되돌릴 수 있다
(`ActivityRepository.unmerge_document()`).

판정과 뿌리 선택은 `src/core/services/refinement/dedup.py`의
`find_same_source_repost_candidates()`가 소유한다 — 왜 그 조건인지도 거기 적혀 있다.
소스가 걸친 병합은 **이 스크립트가 하지 않는다**(판별자가 없어 보류 중이다 —
`docs/duplicate-merge-plan.md`).
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402
from scripts.env_file import load_env_file  # noqa: E402
from src.core.services.refinement.dedup import (  # noqa: E402
    find_same_source_repost_candidates,
)
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.repositories.activity_repository import ActivityRepository  # noqa: E402

#: 한 번에 읽어 들일 문서 수 상한. 전부 한 번에 읽는 이유: 판정이 **그룹 전체**를 봐야 하고,
#: 쪼개서 읽으면 같은 모집의 일부가 다른 묶음에 떨어져 뿌리가 둘로 갈린다.
_FETCH_LIMIT = 100_000


def main(argv: list[str] | None = None) -> int:
    force_utf8_output()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run", action="store_true", help="무엇이 묶일지만 세고 DB에는 쓰지 않는다"
    )
    parser.add_argument("--source", default="", help="이 소스만 본다(생략하면 전부)")
    args = parser.parse_args(argv)

    load_env_file()
    repo = ActivityRepository(get_batch_db())
    activities, _ = repo.find_many_typed(limit=_FETCH_LIMIT, include_unpublished=True)
    if args.source:
        activities = [a for a in activities if a.source == args.source]

    candidates = find_same_source_repost_candidates(activities)
    by_source = Counter(c.duplicate_opportunity_id.split(":", 1)[0] for c in candidates)
    roots = {c.primary_opportunity_id for c in candidates}

    merged = failed = 0
    if not args.dry_run:
        for candidate in candidates:
            if repo.merge_documents(
                candidate.primary_opportunity_id,
                candidate.duplicate_opportunity_id,
                confidence=candidate.similarity,
            ):
                merged += 1
            else:
                failed += 1

    print(
        json.dumps(
            {
                "scanned": len(activities),
                "groups": len(roots),
                "would_merge" if args.dry_run else "merged": len(candidates)
                if args.dry_run
                else merged,
                "failed": failed,
                "by_source": dict(by_source.most_common()),
                "dry_run": args.dry_run,
            },
            ensure_ascii=False,
        )
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
