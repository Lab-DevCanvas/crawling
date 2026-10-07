"""변경 작업을 공고별로 색인한다. 완료 벡터 재사용·최신 버전 확인·실패 격리를 담당한다."""

from src.core.ports.ai_search import EmbeddingPort, KeywordRetrieverPort
from src.core.ports.search_sync import SearchEventReaderPort, SearchSyncStorePort
from src.core.services.search_indexing import prepare_chunks
from src.shared.errors.ai_search import AISearchLimitError


async def sync_once(
    events: SearchEventReaderPort,
    store: SearchSyncStorePort,
    reader: KeywordRetrieverPort,
    embedding: EmbeddingPort,
    limit: int = 10,
) -> dict[str, int]:
    incoming = events.after(store.cursor(), 100)
    store.ingest(incoming)
    summary = {"received": len(incoming), "done": 0, "failed": 0, "embedded": 0, "reused": 0}
    jobs = store.pending(limit)
    if not jobs:
        return summary
    cached = store.cached_embeddings()
    for job in jobs:
        try:
            candidates = await reader.reload([job["detail_id"]])
            records = []
            for key, (candidate, text) in prepare_chunks(candidates).items():
                if key in cached:
                    vector = cached[key]
                    summary["reused"] += 1
                else:
                    vector = await embedding.embed(text, document=True)
                    store.checkpoint(key, vector)
                    cached[key] = vector
                    summary["embedded"] += 1
                records.append((key, candidate, vector))
            fresh = await reader.reload([job["detail_id"]])
            if [(c.detail_id, c.source_version) for c in candidates] != [
                (c.detail_id, c.source_version) for c in fresh
            ]:
                raise ValueError("source changed during embedding")
            store.finish(job, records)
            summary["done"] += 1
        except AISearchLimitError:
            store.defer(job)
            break
        except Exception as exc:
            # 외부 응답 본문/공고/비밀값 대신 예외 종류만 남긴다.
            store.fail(job, type(exc).__name__)
            summary["failed"] += 1
    return summary
