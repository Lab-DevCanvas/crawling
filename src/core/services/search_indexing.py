"""재개 가능한 원장/표본 색인 배치. 완료 벡터를 별도 저장하고 완성된 결과만 검색 세대로 교체한다."""

import asyncio
import hashlib
import json
import re
from collections.abc import Container, Iterator
from dataclasses import dataclass, replace
from itertools import product

from src.core.ports.ai_search import EmbeddingPort, SearchIndexWriterPort
from src.core.ports.chunking import ChunkerPort
from src.core.types.ai_search import SearchCandidate
from src.shared.config.variants import CHUNK_STRATEGY_CHAR, CHUNK_STRATEGY_SPLIT
from src.shared.errors.ai_search import AIProviderError


@dataclass
class IndexSummary:
    documents: int
    chunks: int
    embedded: int
    reused: int


ChunkMap = dict[str, tuple[SearchCandidate, str]]


def _inputs(candidate: SearchCandidate, strategy: str) -> Iterator[SearchCandidate]:
    """실제 마감일이 있으면 상태 배지의 잔여일만 제거하고 빈 목록의 과거 표기도 허용한다."""
    if strategy not in (CHUNK_STRATEGY_CHAR, CHUNK_STRATEGY_SPLIT):
        yield candidate
        return
    evidence = candidate.evidence
    if not evidence or evidence[0].evidence_id != f"{candidate.detail_id}:fields":
        yield candidate
        return
    try:
        fields = json.loads(evidence[0].original_quote)
    except ValueError:
        yield candidate
        return
    if not isinstance(fields, dict):
        yield candidate
        return
    tail = evidence[1:]
    if fields.get("period_end") and candidate.document.get("source") in ("allcon", "lh_apply"):
        tail = [
            replace(
                e,
                original_quote=re.sub(
                    r"(?m)^(status: (?:접수중|접수예정|공고중)) *D-[0-9]{1,4}$",
                    r"\1",
                    e.original_quote,
                ),
            )
            if e.kind == "source_text"
            else e
            for e in tail
        ]
    if strategy == CHUNK_STRATEGY_SPLIT:
        # 필드 변환에서 빈 목록과 null을 모두 생략하므로 표기 조합을 만들지 않는다.
        yield replace(candidate, evidence=[evidence[0], *tail])
        return
    keys = [k for k in ("benefits", "regions") if k in fields and fields[k] in (None, [])]
    empty: list[str] = []
    for values in product((None, empty), repeat=len(keys)):
        variant = dict(zip(keys, values, strict=True))
        first = evidence[0]
        if any(fields[k] != v for k, v in variant.items()):
            first = replace(first, original_quote=json.dumps(fields | variant, ensure_ascii=False))
        yield replace(candidate, evidence=[first, *tail])


async def chunk_options(candidate: SearchCandidate, chunker: ChunkerPort) -> list[ChunkMap]:
    """표기별로 공고 전체를 자른다. 저장할 근거는 항상 최신 원본이다."""
    options = []
    for item in _inputs(candidate, chunker.name):
        chunks: ChunkMap = {}
        for chunk in await chunker.cut(item):
            digest = hashlib.sha256(chunk.encode()).hexdigest()
            chunks[f"{candidate.detail_id}:{chunker.name}:{digest}"] = (candidate, chunk)
        options.append(chunks)
    return options


def select_chunks(options: list[ChunkMap], cached: Container[str]) -> ChunkMap:
    """누락이 가장 적은 단일 표기를 고른다. 동률이면 빈 값을 null로 통일한다."""
    return min(options, key=lambda option: sum(key not in cached for key in option))


async def prepare_chunks(
    candidates: list[SearchCandidate], chunker: ChunkerPort, cached: Container[str] = ()
) -> dict[str, tuple[SearchCandidate, str]]:
    """사전 점검과 실제 색인에서 동일한 청크 ID·텍스트를 사용한다.

    **ID는 chunk_options에서만 만든다.** 모양이 `{공고}:{전략}:{내용 SHA-256}`이고 그것이 임베딩 캐시의
    키다 — 전략마다 따로 만들면 한 전략의 ID 모양이 달라져도 아무것도 실패하지 않고, 그때
    이전에 만든 벡터를 아무도 찾지 못해 전량을 다시 임베딩한다. 전략은 **어떻게 자르는가**와
    **자기 이름**만 정한다.
    """
    chunks: dict[str, tuple[SearchCandidate, str]] = {}
    for candidate in candidates:
        chunks.update(select_chunks(await chunk_options(candidate, chunker), cached))
    return chunks


async def index_candidates(
    candidates: list[SearchCandidate],
    embedding: EmbeddingPort,
    store: SearchIndexWriterPort,
    chunker: ChunkerPort,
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
    for chunk_id, (candidate, chunk) in (await prepare_chunks(candidates, chunker, cached)).items():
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
