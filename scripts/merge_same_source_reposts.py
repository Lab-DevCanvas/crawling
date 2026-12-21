"""**같은 소스가 같은 모집을 다시 올린 문서**를 하나로 묶고, 잘못 묶인 것을 되돌린다. AI를 쓰지 않는다.

실행법:
    python scripts/merge_same_source_reposts.py --dry-run
    python scripts/merge_same_source_reposts.py --dry-run --source linkareer_activity
    python scripts/merge_same_source_reposts.py

정기 회차에서는 소스를 저장한 직후 같은 판정이 자동으로 돈다
(`src/core/services/collection/crawl_runner.py`의 `merge_reposts()`). 이 스크립트는 판정 규칙을 바꾼 뒤
기존 문서 전체에 다시 적용할 때 쓴다 — 지금 규칙으로는 묶이면 안 되는 문서를 먼저 떼어 내고, 남은
재게시를 묶는다.

**지우지 않는다.** 흡수된 문서는 그대로 남고 `merged_into`가 뿌리를 가리킬 뿐이다 — 목록
조회가 기본적으로 가리고(`include_merged`로 볼 수 있다), 잘못 묶으면 되돌릴 수 있다
(`ActivityRepository.unmerge_document()`).

판정과 뿌리 선택은 `src/core/services/refinement/dedup.py`가 소유한다 — 왜 그 조건인지도 거기 적혀
있다. 소스가 걸친 병합은 **이 스크립트가 하지 않는다**(판별자가 없어 보류 중이다 —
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
    find_mismatched_reposts,
    find_same_source_repost_candidates,
)
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.repositories.activity_repository import ActivityRepository  # noqa: E402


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
    subjects = repo.repost_subjects(args.source)
    mismatched = find_mismatched_reposts(subjects)
    released = 0
    if mismatched and not args.dry_run:
        released = sum(repo.unmerge_document(one) for one in mismatched)
        # 떼어 낸 문서끼리 서로 재게시일 수 있어 다시 읽는다.
        subjects = repo.repost_subjects(args.source)

    candidates = find_same_source_repost_candidates(subjects)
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
                "scanned": len(subjects),
                "would_release" if args.dry_run else "released": (
                    len(mismatched) if args.dry_run else released
                ),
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
    incomplete = not args.dry_run and released < len(mismatched)
    return 1 if failed or incomplete else 0


if __name__ == "__main__":
    raise SystemExit(main())
