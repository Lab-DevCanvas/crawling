"""수집 변경 큐 워커 진입점. MongoDB 누락 이벤트를 복구하고 색인 상태는 PostgreSQL에 쓴다.

실행: python scripts/run_search_sync.py [--once] [--poll-seconds 10] [--max-new-per-day 500]
로직: src/core/services/search_sync.py. 같은 세대의 워커는 PostgreSQL 잠금으로 하나만 실행한다.
"""

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.audit_trail import audited_round  # noqa: E402
from scripts.variant_cli import chunker_or_exit, index_settings_or_exit  # noqa: E402
from src.core.services.search_sync import sync_once  # noqa: E402
from src.infra.ai_google import GoogleAI  # noqa: E402
from src.infra.ai_retrieval import ActivityRetriever  # noqa: E402
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.raw_document_reader import MongoRawDocumentReader  # noqa: E402
from src.infra.repositories.activity_repository import ActivityRepository  # noqa: E402
from src.infra.repositories.search_event_repository import SearchEventRepository  # noqa: E402
from src.infra.repositories.search_index_repository import SearchIndexRepository  # noqa: E402
from src.shared.config import get_settings  # noqa: E402
from src.shared.errors.ai_search import AISearchLimitError  # noqa: E402
from src.shared.observability.logging_setup import configure_logging  # noqa: E402


def record_coverage(
    activities: ActivityRepository, store: SearchIndexRepository, maximum: int
) -> dict[str, int]:
    """원장과 현재 세대를 대조해 ID 없는 출처별 집계를 갱신한다."""
    now = datetime.now(ZoneInfo("Asia/Seoul"))
    targets = activities.vector_targets(now.date())
    states, used = store.vector_states(list(targets), now.date().isoformat())
    counts: dict[str, dict[str, int]] = {}
    for key, source in targets.items():
        row = counts.setdefault(source, dict(indexed=0, pending=0, dead=0, missing=0))
        state = states.get(key, "missing")
        row[state if state in row else "missing"] += 1
    activities.save_vector_coverage(
        {
            "checked_at": now.isoformat(),
            "used": used,
            "limit": maximum,
            "sources": [{"source": name, **row} for name, row in sorted(counts.items())],
        }
    )
    return {
        "vector_total": len(targets),
        "vector_indexed": sum(row["indexed"] for row in counts.values()),
    }


async def run(once: bool, poll_seconds: float, max_new_per_day: int) -> None:
    s = get_settings()
    index = index_settings_or_exit(s.search_variant)
    # 전수 배치와 **같은 전략**을 받아야 한다. 다르면 워커가 다른 ID의 청크를 살아 있는 세대에
    # 써 넣고, 세대 행의 전략은 그대로라 아무것도 실패하지 않는다 — 조용히 섞인다.
    chunker = chunker_or_exit(s.search_variant)
    store = SearchIndexRepository(
        s.ai_postgres_dsn,
        s.search_index_generation,
        index.model,
        index.dimension,
        index.chunker,
    )
    store.initialize_sync()
    db = get_batch_db()
    events = SearchEventRepository(db)
    activities = ActivityRepository(db)
    reader = ActivityRetriever(activities, MongoRawDocumentReader(db))
    google = GoogleAI(
        s.google_ai_studio_api_key,
        s.ai_query_model,
        s.ai_generation_model,
        index.model,
        index.dimension,
        s.ai_provider_timeout_seconds,
        base_url=s.google_generative_base_url,
    )

    class BudgetedEmbedding:
        async def embed(self, text: str, *, document: bool = False) -> list[float]:
            today = datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
            if not store.reserve(today, max_new_per_day):
                raise AISearchLimitError()
            return await google.embed(text, document=document)

    # 잠금의 키는 저장소가 소유한다 — 진입점마다 적으면 한 글자가 달라진 순간 서로를 막지 못한다.
    with store.generation_lock() as locked:
        if not locked:
            raise RuntimeError("worker already running")
        if s.ai_index_events_enabled:
            activities.recover_missing_events(
                datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat()
            )
        elif once:
            # 수집 시 쓰기 스위치와 분리된 증분 회차의 누락 점검.
            today = datetime.now(ZoneInfo("Asia/Seoul")).date()
            targets = activities.vector_targets(today)
            states, _ = store.vector_states(list(targets), today.isoformat())
            activities.enqueue_untracked([i for i in targets if i not in states], today)
        next_check = 0.0
        while True:
            result = await sync_once(events, store, reader, BudgetedEmbedding(), chunker, limit=100)
            if once or asyncio.get_running_loop().time() >= next_check:
                try:
                    result.update(
                        await asyncio.to_thread(record_coverage, activities, store, max_new_per_day)
                    )
                except Exception as exc:
                    print("coverage unavailable", type(exc).__name__, file=sys.stderr)
                next_check = asyncio.get_running_loop().time() + 900
            if once or any(result.values()):
                print(json.dumps(result), flush=True)
            if once:
                return
            await asyncio.sleep(poll_seconds)


def main(argv: list[str] | None = None) -> int:
    # 로그 모양과 추적 식별자를 **인자를 보기 전에** 세운다. 이유는
    # `scripts/index_ai_search.py`의 같은 줄에 있다.
    configure_logging(get_settings())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--poll-seconds", type=float, default=10)
    parser.add_argument("--max-new-per-day", type=int, default=500)
    args = parser.parse_args(argv)
    if args.poll_seconds < 1 or args.max_new_per_day < 1:
        parser.error("poll-seconds와 max-new-per-day는 1 이상이어야 합니다.")
    # 한 회차의 **경계**를 감사 원장에 남긴다. 상시로 도는 쓰임(`--once`가 아닌 길)은 경계가
    # 없으므로 남기지 않는다 — 끝이 없는 회차 하나로 기록에 남아 "끝나지 않은 회차"를 세는
    # 쪽을 영구히 빨갛게 만든다.
    if args.once:
        with audited_round("search_sync.once"):
            asyncio.run(run(args.once, args.poll_seconds, args.max_new_per_day))
    else:
        asyncio.run(run(args.once, args.poll_seconds, args.max_new_per_day))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
