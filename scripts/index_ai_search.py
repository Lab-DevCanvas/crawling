"""RAG 색인 배치 진입점. 검색/저장은 infra 어댑터에 위임한다.

실행: python scripts/index_ai_search.py --limit 100
범위: 완료 벡터를 보존해 재개하고 설정된 검색 세대를 표본 최대 limit건으로 교체한다.
--all은 운영 원장을 직접 전수 조회한다. --dry-run은 외부 임베딩 호출 없이 청크 수를 점검한다.
429/일시적 서버 오류만 제한적으로 재시도하며 MongoDB 쓰기나 인덱스 생성은 하지 않는다.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.audit_trail import audited_round  # noqa: E402
from scripts.variant_cli import chunker_or_exit, index_settings_or_exit  # noqa: E402
from src.core.services.search_indexing import index_candidates, prepare_chunks  # noqa: E402
from src.core.types.ai_search import SearchIntent  # noqa: E402
from src.infra.ai_google import GoogleAI  # noqa: E402
from src.infra.ai_retrieval import ActivityRetriever  # noqa: E402
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.raw_document_reader import MongoRawDocumentReader  # noqa: E402
from src.infra.repositories.activity_repository import ActivityRepository  # noqa: E402
from src.infra.repositories.search_index_repository import SearchIndexRepository  # noqa: E402
from src.shared.config import get_settings  # noqa: E402
from src.shared.observability.logging_setup import configure_logging  # noqa: E402


async def run(
    limit: int,
    interval_seconds: float = 6,
    max_retries: int = 3,
    *,
    all_documents: bool = False,
    dry_run: bool = False,
    max_new_chunks: int = 10000,
) -> None:
    s = get_settings()
    index = index_settings_or_exit(s.search_variant)
    chunker = chunker_or_exit(s.search_variant)
    repository = SearchIndexRepository(
        s.ai_postgres_dsn,
        s.search_index_generation,
        index.model,
        index.dimension,
        index.chunker,
    )
    repository.initialize()
    # **같은 세대를 두 프로세스가 동시에 쓰지 못하게 한다.** 전에는 증분 워커만 이 잠금을
    # 잡았고 전수 배치는 잡지 않았다 — 운영 문서가 "사람이 워커를 멈추고 돌린다"로 그 빈 곳을
    # 메우고 있었다. 사람이 기억해야 하는 울타리는 울타리가 아니다.
    #
    # 거절이 조용한 덮어쓰기보다 낫다: 덮어쓰면 그 사이 색인된 공고가 사라지고 그 작업은 이미
    # 완료로 마감돼 다시 색인되지 않는다.
    with repository.generation_lock() as locked:
        if not locked:
            raise SystemExit(
                "같은 세대를 이미 다른 프로세스가 쓰고 있다 — 증분 색인 워커나 다른 전수 "
                "배치를 먼저 멈출 것"
            )
        google = GoogleAI(
            s.google_ai_studio_api_key,
            s.ai_query_model,
            s.ai_generation_model,
            index.model,
            index.dimension,
            s.ai_provider_timeout_seconds,
            base_url=s.google_generative_base_url,
        )
        db = get_batch_db()
        reader = ActivityRetriever(ActivityRepository(db), MongoRawDocumentReader(db))
        candidates = (
            await reader.scan() if all_documents else await reader.retrieve(SearchIntent(""), limit)
        )
        cached = repository.cached_embeddings()
        chunks = await prepare_chunks(candidates, chunker, cached)
        new = {key: value for key, value in chunks.items() if key not in cached}
        print(
            json.dumps(
                {
                    "documents": len(candidates),
                    "chunks": len(chunks),
                    "new_chunks": len(new),
                    "reused_chunks": len(chunks) - len(new),
                    "new_utf8_bytes": sum(len(text.encode()) for _, text in new.values()),
                    "generation": s.search_index_generation,
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        if dry_run:
            return
        if len(new) > max_new_chunks:
            raise ValueError(
                "신규 청크가 max-new-chunks 상한을 초과했습니다. dry-run 결과를 확인하세요."
            )
        print(
            f"대상 공고 {len(candidates)}건. 완료 벡터를 저장하며 재실행 시 이어갑니다.", flush=True
        )
        summary = await index_candidates(
            candidates,
            google,
            repository,
            chunker,
            interval_seconds=interval_seconds,
            max_retries=max_retries,
        )
        print(f"색인 완료: generation={s.search_index_generation}, {summary}")

        from scripts.console import force_utf8_output  # noqa: E402

        force_utf8_output()


def main(argv: list[str] | None = None) -> int:
    # 로그 모양과 추적 식별자를 **인자를 보기 전에** 세운다. 인자가 틀려 바로 끝나는 길에서도
    # 그 사유가 거를 수 있는 줄로 남아야 하고, 그 줄이 없으면 알림이 들고 온 글자로 이 회차의
    # 로그를 찾을 수 없다.
    configure_logging(get_settings())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", dest="all_documents")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--max-new-chunks", type=int, default=10000)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--interval-seconds", type=float, default=6)
    parser.add_argument("--max-retries", type=int, default=3)
    args = parser.parse_args(argv)
    if not 1 <= args.limit <= 1000:
        parser.error("limit은 1~1000입니다.")
    if not 0 <= args.interval_seconds <= 60 or not 0 <= args.max_retries <= 5:
        parser.error("interval-seconds는 0~60, max-retries는 0~5입니다.")
    if args.max_new_chunks < 0:
        parser.error("max-new-chunks는 0 이상입니다.")
    # 전수 색인은 **한 번 돌리는 일**이라 경계가 분명하다. 시작을 먼저 적어 두면, 여섯 시간
    # 걸리는 회차가 중간에 죽었을 때 "끝이 없는 회차"로 눈에 보인다 — 끝만 적으면 그 회차는
    # 기록에 아예 없었던 것이 된다.
    with audited_round("index_ai_search.all" if args.all_documents else "index_ai_search.batch"):
        asyncio.run(
            run(
                args.limit,
                args.interval_seconds,
                args.max_retries,
                all_documents=args.all_documents,
                dry_run=args.dry_run,
                max_new_chunks=args.max_new_chunks,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
