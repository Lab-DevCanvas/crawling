"""변경 작업을 공고별로 색인한다. 완료 벡터 재사용·최신 버전 확인·실패 격리를 담당한다."""

from src.core.ports.ai_search import EmbeddingPort, KeywordRetrieverPort
from src.core.ports.search_sync import SearchEventReaderPort, SearchSyncStorePort
from src.core.services.search_indexing import prepare_chunks
from src.shared.errors.ai_search import AIProviderError, AISearchLimitError


async def sync_once(
    events: SearchEventReaderPort,
    store: SearchSyncStorePort,
    reader: KeywordRetrieverPort,
    embedding: EmbeddingPort,
    limit: int = 10,
) -> dict[str, int]:
    incoming = events.after(store.cursor(), 100)
    store.ingest(incoming)
    # `deferred`가 필요한 이유: 한도에 걸려 미뤄진 작업은 실패도 완료도 아니라 다른 세 수치가
    # 모두 0이 된다. 그러면 **"할 일이 없었다"와 "할 일이 있었지만 한도 때문에 못 했다"가 같은
    # 모양**이 되고, 부르는 쪽은 큐가 비었다고 판단해 초록으로 끝낸다 — 큐는 그대로다.
    summary = {
        "received": len(incoming),
        "done": 0,
        "failed": 0,
        "embedded": 0,
        "reused": 0,
        "deferred": 0,
    }
    jobs = store.pending(limit)
    if not jobs:
        return summary
    for job in jobs:
        stage = "source_read"
        try:
            candidates = await reader.reload([job["detail_id"]])
            chunks = prepare_chunks(candidates)
            stage = "cache_read"
            cached = store.cached_embeddings(list(chunks))
            records = []
            for key, (candidate, text) in chunks.items():
                if key in cached:
                    vector = cached[key]
                    summary["reused"] += 1
                else:
                    stage = "embedding"
                    vector = await embedding.embed(text, document=True)
                    stage = "checkpoint"
                    store.checkpoint(key, vector)
                    cached[key] = vector
                    summary["embedded"] += 1
                records.append((key, candidate, vector))
            stage = "source_recheck"
            fresh = await reader.reload([job["detail_id"]])
            if [(c.detail_id, c.source_version) for c in candidates] != [
                (c.detail_id, c.source_version) for c in fresh
            ]:
                raise ValueError("source changed during embedding")
            stage = "finish"
            store.finish(job, records)
            summary["done"] += 1
        except AISearchLimitError:
            store.defer(job)
            summary["deferred"] += 1
            break
        except Exception as exc:
            # 외부 응답 본문/공고/비밀값 대신 예외 종류만 남긴다.
            reason = type(exc).__name__
            if isinstance(exc, AIProviderError) and exc.status_code is not None:
                reason += f":{exc.status_code}"
            store.fail(job, reason, stage)
            summary["failed"] += 1
    return summary
