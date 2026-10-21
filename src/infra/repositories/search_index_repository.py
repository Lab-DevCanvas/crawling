"""pgvector 검색 세대 저장소. 모델/차원을 세대별로 고정하고 완성된 세대를 원자적으로 교체한다."""

import asyncio
import json
import logging
import math
import time
from dataclasses import asdict

from pydantic import TypeAdapter

from src.core.types.ai_search import SearchCandidate
from src.shared.errors.ai_search import AISearchUnavailableError


class SearchIndexRepository:
    def __init__(self, dsn: str, generation: str, model: str, dimension: int):
        self.dsn, self.generation, self.model, self.dimension = dsn, generation, model, dimension
        if not 1 <= dimension <= 3072:
            raise ValueError("embedding dimension must be 1..3072")

    def _connect(self):
        import psycopg

        return psycopg.connect(self.dsn, connect_timeout=3, options="-c statement_timeout=5000")

    def initialize(self) -> None:
        with self._connect() as connection:
            connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
            connection.execute("""CREATE TABLE IF NOT EXISTS rag_generations (
                generation text PRIMARY KEY, model text NOT NULL, dimension integer NOT NULL,
                chunk_version integer NOT NULL, completed_at timestamptz NOT NULL DEFAULT now())""")
            connection.execute("""CREATE TABLE IF NOT EXISTS rag_chunks (
                generation text NOT NULL REFERENCES rag_generations(generation) ON DELETE CASCADE,
                chunk_id text NOT NULL, detail_id text NOT NULL, candidate jsonb NOT NULL,
                embedding vector NOT NULL, PRIMARY KEY(generation, chunk_id))""")
            connection.execute("""CREATE TABLE IF NOT EXISTS rag_embedding_cache (
                generation text NOT NULL, model text NOT NULL, dimension integer NOT NULL,
                chunk_id text NOT NULL, embedding vector NOT NULL,
                PRIMARY KEY(generation,model,dimension,chunk_id))""")
            connection.execute(
                "CREATE INDEX IF NOT EXISTS rag_chunks_detail ON rag_chunks(generation, detail_id)"
            )

    def checkpoint(self, chunk_id: str, vector: list[float]) -> None:
        """완료한 벡터만 별도 저장한다. 검색 중인 세대에는 영향을 주지 않는다."""
        value = self._vector(vector)
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO rag_embedding_cache VALUES (%s,%s,%s,%s,%s::vector)
                   ON CONFLICT (generation,model,dimension,chunk_id) DO NOTHING""",
                (self.generation, self.model, self.dimension, chunk_id, value),
            )

    def cached_embeddings(self, chunk_ids: list[str] | None = None) -> dict[str, list[float]]:
        """증분은 지정 키만, 전수 배치는 생략 시 전체를 읽는다. 읽기만 제한 재시도한다."""
        from psycopg import OperationalError
        from psycopg.errors import QueryCanceled

        if chunk_ids == []:
            return {}
        for attempt in range(3):
            try:
                return self._cached_embeddings(chunk_ids)
            except (OperationalError, QueryCanceled) as exc:
                logging.getLogger(__name__).warning(
                    "rag_cache_read_retry generation=%s attempt=%s error_type=%s",
                    self.generation,
                    attempt + 1,
                    type(exc).__name__,
                )
                if attempt == 2:
                    raise
                time.sleep(0.2 * 2**attempt)
        raise AssertionError("unreachable")

    def _cached_embeddings(self, chunk_ids: list[str] | None) -> dict[str, list[float]]:
        """동일 세대·모델·차원에서만 벡터를 재사용한다. 변경 시 호출 전에 실패한다."""
        with self._connect() as connection:
            metadata = connection.execute(
                "SELECT model,dimension FROM rag_generations WHERE generation=%s",
                (self.generation,),
            ).fetchone()
            if metadata is not None and metadata != (self.model, self.dimension):
                raise ValueError("model changes require a new generation")
            key_filter = " AND chunk_id = ANY(%s)" if chunk_ids is not None else ""
            key_params = (chunk_ids,) if chunk_ids is not None else ()
            rows = connection.execute(
                "SELECT chunk_id, embedding::text FROM rag_chunks WHERE generation=%s" + key_filter,
                (self.generation, *key_params),
            ).fetchall()
            pending = connection.execute(
                """SELECT chunk_id,embedding::text FROM rag_embedding_cache
                   WHERE generation=%s AND model=%s AND dimension=%s"""
                + key_filter,
                (self.generation, self.model, self.dimension, *key_params),
            ).fetchall()
            return {key: json.loads(value) for key, value in [*rows, *pending]}

    def replace(self, records: list[tuple[str, SearchCandidate, list[float]]]) -> None:
        """전체 입력 검증 후 한 트랜잭션으로 교체한다. 실패하면 이전 세대가 유지된다."""
        for _, _, vector in records:
            self._vector(vector)
        with self._connect() as connection:
            previous = connection.execute(
                "SELECT model, dimension FROM rag_generations WHERE generation=%s FOR UPDATE",
                (self.generation,),
            ).fetchone()
            if previous and previous != (self.model, self.dimension):
                raise ValueError("model changes require a new generation")
            connection.execute(
                "DELETE FROM rag_generations WHERE generation=%s", (self.generation,)
            )
            connection.execute(
                "INSERT INTO rag_generations(generation,model,dimension,chunk_version) VALUES (%s,%s,%s,1)",
                (self.generation, self.model, self.dimension),
            )
            with connection.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO rag_chunks VALUES (%s,%s,%s,%s::jsonb,%s::vector)",
                    [
                        (
                            self.generation,
                            chunk_id,
                            c.detail_id,
                            json.dumps(asdict(c)),
                            self._vector(vector),
                        )
                        for chunk_id, c, vector in records
                    ],
                )

    def _vector(self, vector: list[float]) -> str:
        if (
            len(vector) != self.dimension
            or not all(math.isfinite(v) for v in vector)
            or not any(vector)
        ):
            raise ValueError("invalid embedding")
        return json.dumps(vector)

    async def search(self, vector: list[float], limit: int) -> list[SearchCandidate]:
        def read():
            with self._connect() as connection:
                metadata = connection.execute(
                    "SELECT model,dimension FROM rag_generations WHERE generation=%s",
                    (self.generation,),
                ).fetchone()
                if metadata != (self.model, self.dimension):
                    raise ValueError("index generation not ready or model mismatch")
                # Exact cosine search is the local baseline. Overfetch chunks before opportunity fusion.
                rows = connection.execute(
                    """SELECT candidate FROM rag_chunks WHERE generation=%s
                       ORDER BY embedding <=> %s::vector LIMIT %s""",
                    (self.generation, self._vector(vector), limit * 4),
                ).fetchall()
                result: dict[str, SearchCandidate] = {}
                for (payload,) in rows:
                    candidate = TypeAdapter(SearchCandidate).validate_python(payload)
                    result.setdefault(candidate.detail_id, candidate)
                return list(result.values())[:limit]

        try:
            return await asyncio.to_thread(read)
        except Exception:
            raise AISearchUnavailableError(
                "벡터 색인이 준비되지 않았거나 조회에 실패했습니다."
            ) from None

    def initialize_sync(self) -> None:
        """큐·커서는 원장 계정과 분리해 PostgreSQL에만 기록한다."""
        self.initialize()
        with self._connect() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS rag_sync_cursor (
                generation text PRIMARY KEY, revision bigint NOT NULL DEFAULT 0)""")
            c.execute("""CREATE TABLE IF NOT EXISTS rag_sync_jobs (
                generation text NOT NULL, detail_id text NOT NULL, revision bigint NOT NULL,
                state text NOT NULL DEFAULT 'pending', attempts integer NOT NULL DEFAULT 0,
                available_at timestamptz NOT NULL DEFAULT now(), error text,
                PRIMARY KEY(generation,detail_id))""")
            c.execute("""CREATE TABLE IF NOT EXISTS rag_sync_budget (
                generation text NOT NULL, day date NOT NULL, used integer NOT NULL,
                PRIMARY KEY(generation,day))""")

            c.execute("""CREATE TABLE IF NOT EXISTS rag_sync_failures (
                id bigserial PRIMARY KEY, generation text NOT NULL, detail_id text NOT NULL,
                revision bigint NOT NULL, attempt integer NOT NULL, stage text NOT NULL,
                error_type text NOT NULL, failed_at timestamptz NOT NULL DEFAULT now())""")
            c.execute("""CREATE INDEX IF NOT EXISTS rag_sync_failures_job
                ON rag_sync_failures(generation, detail_id, failed_at)""")

    def cursor(self) -> int:
        with self._connect() as c:
            row = c.execute(
                "SELECT revision FROM rag_sync_cursor WHERE generation=%s", (self.generation,)
            ).fetchone()
            return row[0] if row else 0

    def ingest(self, events: list[dict]) -> None:
        if not events:
            return
        with self._connect() as c:
            for e in events:
                c.execute(
                    """INSERT INTO rag_sync_jobs(generation,detail_id,revision) VALUES (%s,%s,%s)
                    ON CONFLICT(generation,detail_id) DO UPDATE SET revision=excluded.revision,
                    state='pending',attempts=0,available_at=now(),error=NULL
                    WHERE rag_sync_jobs.revision < excluded.revision""",
                    (self.generation, e["detail_id"], e["revision"]),
                )
            c.execute(
                """INSERT INTO rag_sync_cursor VALUES (%s,%s) ON CONFLICT(generation)
                DO UPDATE SET revision=GREATEST(rag_sync_cursor.revision,excluded.revision)""",
                (self.generation, max(e["revision"] for e in events)),
            )

    def pending(self, limit: int) -> list[dict]:
        with self._connect() as c:
            rows = c.execute(
                """SELECT detail_id,revision FROM rag_sync_jobs WHERE generation=%s
                AND state='pending' AND available_at<=now() ORDER BY revision LIMIT %s""",
                (self.generation, limit),
            ).fetchall()
            return [{"detail_id": i, "revision": r} for i, r in rows]

    def reserve(self, day: str, maximum: int) -> bool:
        if maximum < 1:
            return False
        with self._connect() as c:
            row = c.execute(
                """INSERT INTO rag_sync_budget VALUES (%s,%s,1)
                ON CONFLICT(generation,day) DO UPDATE SET used=rag_sync_budget.used+1
                WHERE rag_sync_budget.used < %s RETURNING used""",
                (self.generation, day, maximum),
            ).fetchone()
            return row is not None and maximum > 0

    def finish(self, job: dict, records: list[tuple[str, SearchCandidate, list[float]]]) -> None:
        """공고 하나의 청크 교체·삭제와 작업 완료를 한 트랜잭션으로 처리한다."""
        for _, candidate, vector in records:
            if candidate.detail_id != job["detail_id"]:
                raise ValueError("job/document mismatch")
            self._vector(vector)
        with self._connect() as c:
            active = c.execute(
                "SELECT model,dimension FROM rag_generations WHERE generation=%s",
                (self.generation,),
            ).fetchone()
            if active != (self.model, self.dimension):
                raise ValueError("active generation mismatch")
            row = c.execute(
                """SELECT revision FROM rag_sync_jobs WHERE generation=%s AND detail_id=%s
                FOR UPDATE""",
                (self.generation, job["detail_id"]),
            ).fetchone()
            if row is None or row[0] != job["revision"]:
                return
            c.execute(
                "DELETE FROM rag_chunks WHERE generation=%s AND detail_id=%s",
                (self.generation, job["detail_id"]),
            )
            for key, candidate, vector in records:
                c.execute(
                    "INSERT INTO rag_chunks VALUES (%s,%s,%s,%s::jsonb,%s::vector)",
                    (
                        self.generation,
                        key,
                        candidate.detail_id,
                        json.dumps(asdict(candidate)),
                        self._vector(vector),
                    ),
                )
            c.execute(
                """UPDATE rag_sync_jobs SET state='done',error=NULL WHERE generation=%s
                AND detail_id=%s AND revision=%s""",
                (self.generation, job["detail_id"], job["revision"]),
            )

    def fail(self, job: dict, reason: str, stage: str) -> None:
        with self._connect() as c:
            c.execute(
                """WITH failed AS (UPDATE rag_sync_jobs SET attempts=attempts+1,
                state=CASE WHEN attempts>=4 THEN 'dead' ELSE 'pending' END,
                available_at=now()+make_interval(secs=>LEAST(3600,60*power(2,attempts)::integer)),
                error=%s WHERE generation=%s AND detail_id=%s AND revision=%s
                RETURNING generation,detail_id,revision,attempts)
                INSERT INTO rag_sync_failures(generation,detail_id,revision,attempt,stage,error_type)
                SELECT generation,detail_id,revision,attempts,%s,%s FROM failed""",
                (
                    reason[:100],
                    self.generation,
                    job["detail_id"],
                    job["revision"],
                    stage,
                    reason[:100],
                ),
            )

    def defer(self, job: dict) -> None:
        with self._connect() as c:
            c.execute(
                """UPDATE rag_sync_jobs SET available_at=now()+interval '1 hour'
                WHERE generation=%s AND detail_id=%s AND revision=%s""",
                (self.generation, job["detail_id"], job["revision"]),
            )
