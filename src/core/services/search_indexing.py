"""재개 가능한 원장/표본 색인 배치. 완료 벡터를 별도 저장하고 완성된 결과만 검색 세대로 교체한다."""

import asyncio
import hashlib
from dataclasses import dataclass

from src.core.ports.ai_search import EmbeddingPort, SearchIndexWriterPort
from src.core.types.ai_search import SearchCandidate
from src.shared.config.variants import CHUNK_STRATEGY_CHAR
from src.shared.errors.ai_search import AIProviderError


@dataclass
class IndexSummary:
    documents: int
    chunks: int
    embedded: int
    reused: int


def prepare_chunks(candidates: list[SearchCandidate]) -> dict[str, tuple[SearchCandidate, str]]:
    """사전 점검과 실제 색인에서 동일한 청크 ID·텍스트를 사용한다."""
    chunks: dict[str, tuple[SearchCandidate, str]] = {}
    for candidate in candidates:
        text = "\n".join(e.original_quote for e in candidate.evidence)
        for offset in range(0, len(text), 1400):
            chunk = text[offset : offset + 1600]
            digest = hashlib.sha256(chunk.encode()).hexdigest()
            chunks[f"{candidate.detail_id}:{CHUNK_STRATEGY_CHAR}:{digest}"] = (candidate, chunk)
    return chunks


async def index_candidates(
    candidates: list[SearchCandidate],
    embedding: EmbeddingPort,
    store: SearchIndexWriterPort,
    *,
    interval_seconds: float = 0,
    max_retries: int = 0,
) -> IndexSummary:
    if interval_seconds < 0 or not 0 <= max_retries <= 5:
        raise ValueError("invalid indexing rate/retry configuration")
    if not candidates:
        raise ValueError("공개 공고가 없습니다. 기존 색인을 보존합니다.")
    cached = await asyncio.to_thread(store.cached_embeddings)
    records: dict[str, tuple[str, SearchCandidate, list[float]]] = {}
    embedded = reused = 0
    for chunk_id, (candidate, chunk) in prepare_chunks(candidates).items():
        if chunk_id in cached:
            vector = cached[chunk_id]
            reused += 1
        else:
            for attempt in range(max_retries + 1):
                try:
                    vector = await embedding.embed(chunk, document=True)
                    break
                except AIProviderError as exc:
                    if exc.status_code not in (429, 502, 503, 504) or attempt == max_retries:
                        raise
                    await asyncio.sleep(min(30 * 2**attempt, 60))
            await asyncio.to_thread(store.checkpoint, chunk_id, vector)
            embedded += 1
            if interval_seconds:
                await asyncio.sleep(interval_seconds)
        records[chunk_id] = (chunk_id, candidate, vector)
    if not records:
        raise ValueError("색인할 근거 텍스트가 없습니다.")
    await asyncio.to_thread(store.replace, list(records.values()))
    return IndexSummary(len(candidates), len(records), embedded, reused)
