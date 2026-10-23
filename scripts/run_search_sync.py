"""수집 변경 큐 워커 진입점. 원장은 읽고 작업 상태는 PostgreSQL에만 쓴다.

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

from src.core.services.search_sync import sync_once  # noqa: E402
from src.infra.ai_google import GoogleAI  # noqa: E402
from src.infra.ai_retrieval import ActivityRetriever  # noqa: E402
from src.infra.db import get_db  # noqa: E402
from src.infra.raw_document_reader import MongoRawDocumentReader  # noqa: E402
from src.infra.repositories.activity_repository import ActivityRepository  # noqa: E402
from src.infra.repositories.search_event_repository import SearchEventRepository  # noqa: E402
from src.infra.repositories.search_index_repository import SearchIndexRepository  # noqa: E402
from src.shared.config import get_settings  # noqa: E402
from src.shared.config.variants import IndexSettings, active_variant  # noqa: E402
from src.shared.errors.ai_search import AISearchLimitError  # noqa: E402


def _index_settings(requested: str) -> IndexSettings:
    """이 배치가 쓸 임베딩 모델과 차원 — **선언에서 읽는다.**

    배포 환경변수에서 읽으면 "환경이 말하는 모델"과 "요청 경로가 조회할 때 비교하는 모델"이
    갈릴 수 있고, 그러면 배치가 만든 벡터를 요청 경로가 거절한다. 두 쪽이 같은 파일을 읽는다.
    """
    variant = active_variant(requested)
    if variant.index is None:
        raise SystemExit(
            f"변형 '{variant.name}'은 벡터를 쓰지 않는다 — 색인을 돌릴 변형이 아니다. "
            f"pipelines/variants.toml을 확인할 것"
        )
    return variant.index


async def run(once: bool, poll_seconds: float, max_new_per_day: int) -> None:
    s = get_settings()
    index = _index_settings(s.search_variant)
    store = SearchIndexRepository(
        s.ai_postgres_dsn, s.search_index_generation, index.model, index.dimension
    )
    store.initialize_sync()
    db = get_db()
    events = SearchEventRepository(db)
    reader = ActivityRetriever(ActivityRepository(db), MongoRawDocumentReader(db))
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

    with store._connect() as lock:
        lock.autocommit = True
        locked = lock.execute(
            "SELECT pg_try_advisory_lock(hashtext(%s))", ("rag-sync:" + s.search_index_generation,)
        ).fetchone()[0]
        if not locked:
            raise RuntimeError("worker already running")
        while True:
            result = await sync_once(events, store, reader, BudgetedEmbedding())
            if once or any(result.values()):
                print(json.dumps(result), flush=True)
            if once:
                return
            await asyncio.sleep(poll_seconds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--poll-seconds", type=float, default=10)
    parser.add_argument("--max-new-per-day", type=int, default=500)
    args = parser.parse_args()
    if args.poll_seconds < 1 or args.max_new_per_day < 1:
        parser.error("poll-seconds와 max-new-per-day는 1 이상이어야 합니다.")
    asyncio.run(run(args.once, args.poll_seconds, args.max_new_per_day))
