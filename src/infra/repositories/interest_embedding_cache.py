"""자유 관심사 질의 벡터를 검색 캐시에 보관한다. 원문은 해시로만 식별한다."""

import asyncio
import hashlib
import json

from src.core.ports.ai_search import EmbeddingPort
from src.infra.repositories.search_index_repository import SearchIndexRepository
from src.shared.errors.ai_search import AISearchBusyError, AISearchLimitError


class InterestEmbeddingCache:
    def __init__(self, index: SearchIndexRepository, embedding: EmbeddingPort):
        self.index = index
        self.embedding = embedding

    async def interest_embedding(self, text: str) -> list[float]:
        return await asyncio.to_thread(self._read_or_create, text)

    def _read_or_create(self, text: str) -> list[float]:
        key = "interest-query-v1:" + hashlib.sha256(text.encode()).hexdigest()
        index = self.index
        with index._connect() as connection:
            metadata = connection.execute(
                "SELECT model,dimension FROM rag_generations WHERE generation=%s",
                (index.generation,),
            ).fetchone()
            if metadata != (index.model, index.dimension):
                raise ValueError("interest embedding model mismatch")
            params = (index.generation, index.model, index.dimension)
            query = """SELECT embedding::text FROM rag_embedding_cache
                       WHERE generation=%s AND model=%s AND dimension=%s AND chunk_id=%s"""
            row = connection.execute(query, (*params, key)).fetchone()
            if row:
                return json.loads(row[0])
            # Serialize cache misses across API workers; callers can retry busy requests.
            locked = connection.execute(
                "SELECT pg_try_advisory_xact_lock(hashtext(%s))",
                ("interest-query-v1:" + index.generation,),
            ).fetchone()[0]
            if not locked:
                raise AISearchBusyError()
            row = connection.execute(query, (*params, key)).fetchone()
            if row:
                return json.loads(row[0])
            count = connection.execute(
                """SELECT count(*) FROM rag_embedding_cache
                   WHERE generation=%s AND model=%s AND dimension=%s
                   AND chunk_id LIKE 'interest-query-v1:%%'""",
                params,
            ).fetchone()[0]
            if count >= 1000:
                raise AISearchLimitError()
            vector = asyncio.run(self.embedding.embed(text))
            value = index._vector(vector)
            connection.execute(
                """INSERT INTO rag_embedding_cache
                   (generation,model,dimension,chunk_id,embedding)
                   VALUES (%s,%s,%s,%s,%s::vector)""",
                (*params, key, value),
            )
            return vector
