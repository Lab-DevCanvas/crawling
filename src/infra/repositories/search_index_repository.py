"""pgvector 검색 세대 저장소. 모델/차원을 세대별로 고정하고 완성된 세대를 원자적으로 교체한다."""

import asyncio
import hashlib
import json
import logging
import math
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict

from pydantic import TypeAdapter

from src.core.types.ai_search import SearchCandidate
from src.shared.config.variants import CHUNK_STRATEGY_CHAR
from src.shared.errors.ai_search import AISearchUnavailableError


def _sql_safe_strategy(name: str) -> str:
    """전략 이름을 DDL 문장에 넣을 수 있는지 확인하고 그대로 돌려준다.

    **DDL은 바인딩 파라미터를 받지 않는다** — PostgreSQL이 유틸리티 문장에 `%s`를 허용하지 않아
    값을 문장에 박아야 한다. 그래서 박기 전에 모양을 본다: 영소문자·숫자·붙임표뿐이면 따옴표를
    깨뜨릴 수 없다. `assert`로 두지 않는 이유는 그것이 `python -O`에서 사라지기 때문이다 —
    사라지는 검사는 검사가 아니다.
    """
    if not name or not name.replace("-", "").isalnum() or not name.islower():
        raise ValueError(f"청킹 전략 이름에 쓸 수 없는 글자가 있다: {name!r}")
    return name


#: 칸을 더할 때 적는 기본값 — 이 칸이 없던 때 만들어진 세대가 받는 값이다.
_LEGACY_STRATEGY = _sql_safe_strategy(CHUNK_STRATEGY_CHAR)


class SearchIndexRepository:
    #: 같은 세대를 한 프로세스만 쓰게 하는 잠금 이름의 앞자리.
    #:
    #: **키가 한 곳에만 있어야 울타리가 성립한다.** 진입점마다 문자열을 적으면 한 글자가 달라진
    #: 순간 서로를 막지 못하고, 그 사실은 아무것도 실패시키지 않는다 — 두 쪽이 같은 세대를
    #: 동시에 쓰면서 조용히 서로를 덮는다.
    LOCK_PREFIX = "rag-sync:"

    #: 세대 행에서 읽는 "이 벡터가 무엇인가". **한 곳에서 적는다** — 여섯 자리가 각자 적고
    #: 있었고, 그래서 한 자리를 빠뜨리면 그 경로만 다른 전략으로 만든 벡터를 받아들인다.
    IDENTITY_COLUMNS = "model, dimension, chunk_strategy"

    def __init__(
        self,
        dsn: str,
        generation: str,
        model: str,
        dimension: int,
        chunk_strategy: str,
    ):
        self.dsn, self.generation, self.model, self.dimension = dsn, generation, model, dimension
        #: 이 세대의 벡터를 **무엇으로 잘랐는가**. 모델·차원과 같은 급이다 — 셋 중 하나만 달라도
        #: 저장된 벡터와 질의 벡터가 같은 공간에 있지 않다.
        #:
        #: **기본값을 두지 않는다.** 처음에는 지금 전략을 기본값으로 두었는데, 그러면 값을 넘기지
        #: 않는 호출처가 조용히 그 전략으로 고정된다 — 실제로 세 곳이 그랬고, 그중 하나는 다른
        #: 전략으로 만든 세대에 조회 인덱스를 **만들 수 없는** 고장이었다(아무것도 실패하지 않고
        #: 인덱스만 생기지 않는다). 칸이 없던 때 만들어진 세대를 메우는 일은 초기화의 칸 추가가
        #: 맡는다(기본값이 곧 백필이다).
        self.chunk_strategy = chunk_strategy
        if not 1 <= dimension <= 3072:
            raise ValueError("embedding dimension must be 1..3072")
        _sql_safe_strategy(chunk_strategy)

    @property
    def identity(self) -> tuple[str, int, str]:
        """이 저장소가 기대하는 세대의 정체. 세대 행과 이것을 견준다."""
        return (self.model, self.dimension, self.chunk_strategy)

    def _generation_identity(self, connection, *, lock: bool = False):
        """세대 행의 정체를 읽는다. 없으면 `None`."""
        suffix = " FOR UPDATE" if lock else ""
        return connection.execute(
            f"SELECT {self.IDENTITY_COLUMNS} FROM rag_generations WHERE generation=%s{suffix}",
            (self.generation,),
        ).fetchone()

    def _connect(self):
        import psycopg

        return psycopg.connect(self.dsn, connect_timeout=3, options="-c statement_timeout=5000")

    @contextmanager
    def generation_lock(self) -> Iterator[bool]:
        """이 세대를 쓸 권리를 잡는다. 이미 누가 쓰고 있으면 `False`.

        ## 왜 필요한가

        같은 세대를 두 프로세스가 동시에 쓰면 **조용히 서로를 덮는다.** 전수 배치는 세대 행을
        지우고 다시 넣으므로(`replace`), 그 사이 증분이 써 넣은 공고는 사라지고 그 공고의 작업은
        이미 완료로 마감돼 **다시 색인되지 않는다.** 아무것도 실패하지 않고 검색 결과만 낡는다.

        전에는 증분 워커만 이 잠금을 잡았고 전수 배치는 잡지 않았다. 운영 문서가 "사람이 워커를
        멈추고 돌린다"로 그 빈 곳을 메우고 있었다 — **사람이 기억해야 하는 울타리는 울타리가
        아니다.**

        잠금은 **연결이 살아 있는 동안만** 유지된다. 그래서 연결을 쥔 채로 넘겨주고, 블록을
        벗어나면 함께 풀린다.
        """
        with self._connect() as connection:
            connection.autocommit = True
            locked = connection.execute(
                "SELECT pg_try_advisory_lock(hashtext(%s))",
                (self.LOCK_PREFIX + self.generation,),
            ).fetchone()[0]
            yield bool(locked)

    def indexed_document_count(self) -> int:
        """이 세대에서 검색이 볼 수 있는 공고 수. 읽기만 한다 — 평가가 색인을 건드리지 않게 한다."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT count(DISTINCT detail_id) FROM rag_chunks WHERE generation=%s",
                (self.generation,),
            ).fetchone()
            return int(row[0]) if row else 0

    def verify_ready(self) -> None:
        """배포 전에 세대 식별자와 실제 벡터 조회 가능 여부를 확인한다."""
        with self._connect() as connection:
            if self._generation_identity(connection) != self.identity:
                raise ValueError("index generation not ready or model/chunking mismatch")
            row = connection.execute(
                "SELECT vector_dims(embedding) FROM rag_chunks WHERE generation=%s LIMIT 1",
                (self.generation,),
            ).fetchone()
            if row is None or row[0] != self.dimension:
                raise ValueError("index generation empty or vector dimension mismatch")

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
            # 세대가 **무엇으로 자른 벡터인지**를 기억하게 한다.
            #
            # 왜 여기인가: 이 데이터베이스에는 마이그레이션 도구가 없다(Alembic은 다른 저장소를
            # 본다). 그리고 위의 `CREATE TABLE IF NOT EXISTS`는 **이미 있는 표에 칸을 더하지
            # 못한다** — 새 환경에서만 생기고 운영에서는 조용히 빠진다. 그래서 칸을 더하는 문장을
            # 따로 둔다. 멱등하므로 매 기동마다 돌아도 된다.
            #
            # 기본값이 곧 **백필**이다: 이 칸이 없던 때 만들어진 세대는 전부 지금 전략으로 만든
            # 것이므로, 기본값을 적으면 기존 행이 그 값으로 채워진다. 백필을 따로 돌리지 않는
            # 이유이고, 대조를 켜는 쪽(세대 검사)이 레거시 행을 불일치로 보지 않는 이유다.
            #
            # 이제 쓰는 쪽이 값을 **선언에서 받아 적어 넣는다.** 그래도 기본값을 지우지 않는
            # 이유는 되돌리기다 — 지우면 옛 이미지로 롤백한 순간 그 쓰기가 NOT NULL 위반으로
            # 죽는다. 대신 "쓰는 쪽이 값을 넘긴다"를 시험이 지킨다.
            connection.execute(
                "ALTER TABLE rag_generations ADD COLUMN IF NOT EXISTS "
                f"chunk_strategy text NOT NULL DEFAULT '{_LEGACY_STRATEGY}'"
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

    @property
    def vector_index_name(self) -> str:
        suffix = hashlib.sha256(f"{self.generation}:{self.dimension}".encode()).hexdigest()[:20]
        return f"rag_chunks_cosine_{suffix}"

    def warm_vector_index(self) -> int:
        """배포 준비에서 청크 테이블과 활성 인덱스를 공유 버퍼에 읽는다. 요청 경로에서는 호출하지 않는다."""
        with self._connect() as connection:
            connection.execute("SET LOCAL statement_timeout = '60s'")
            row = connection.execute(
                "SELECT indexrelid, indisvalid FROM pg_index WHERE indexrelid=to_regclass(%s)",
                (self.vector_index_name,),
            ).fetchone()
            if row is None:
                return 0  # 인덱스 없는 세대의 정확 검색 경로는 그대로 둔다.
            if not row[1]:
                raise ValueError("vector index is invalid")
            connection.execute("CREATE EXTENSION IF NOT EXISTS pg_prewarm")
            # HNSW도 행 가시성과 ID 확인에 힙을 읽는다. 테이블이 커져도 버퍼의 1/4까지만 예열한다.
            connection.execute("""SELECT pg_prewarm('rag_chunks', 'buffer', 'main', 0,
                LEAST(pg_relation_size('rag_chunks') / current_setting('block_size')::bigint,
                      (SELECT setting::bigint / 4 FROM pg_settings WHERE name='shared_buffers')) - 1)
                WHERE pg_relation_size('rag_chunks') > 0
                """)
            warmed = connection.execute("SELECT pg_prewarm(%s::regclass)", (row[0],)).fetchone()
            return int(warmed[0])

    def build_vector_index(self) -> str:
        """기존 벡터에 세대별 cosine HNSW 인덱스를 만든다. 재임베딩·원장 쓰기는 없다.

        배치에서만 호출한다. 동시 색인을 허용하고 빌드 메모리와 병렬 작업자 수를 제한한다.
        중단된 동시 생성의 invalid 인덱스는 성공으로 취급하지 않는다.
        """
        from psycopg import sql

        if self.dimension > 2000:
            raise ValueError("vector HNSW supports at most 2000 dimensions")
        name = self.vector_index_name
        with self._connect() as connection:
            connection.autocommit = True
            metadata = self._generation_identity(connection)
            if metadata != self.identity:
                raise ValueError("index generation not ready or model/chunking mismatch")
            connection.execute("SET statement_timeout = '10min'")
            connection.execute("SET lock_timeout = '5s'")
            connection.execute("SET maintenance_work_mem = '32MB'")
            connection.execute("SET max_parallel_maintenance_workers = 0")
            connection.execute(
                sql.SQL("""CREATE INDEX CONCURRENTLY IF NOT EXISTS {} ON rag_chunks
                    USING hnsw ((embedding::vector({})) vector_cosine_ops)
                    WHERE generation = {}""").format(
                    sql.Identifier(name), sql.Literal(self.dimension), sql.Literal(self.generation)
                )
            )
            valid = connection.execute(
                "SELECT indisvalid FROM pg_index WHERE indexrelid=to_regclass(%s)", (name,)
            ).fetchone()
            if not valid or not valid[0]:
                raise ValueError("vector index is invalid; inspect and rebuild it before use")
            connection.execute("ANALYZE rag_chunks")
        return name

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
            metadata = self._generation_identity(connection)
            if metadata is not None and metadata != self.identity:
                raise ValueError("model or chunking changes require a new generation")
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
            previous = self._generation_identity(connection, lock=True)
            if previous and previous != self.identity:
                raise ValueError("model or chunking changes require a new generation")
            connection.execute(
                "DELETE FROM rag_generations WHERE generation=%s", (self.generation,)
            )
            connection.execute(
                """INSERT INTO rag_generations(generation,model,dimension,chunk_version,
                   chunk_strategy) VALUES (%s,%s,%s,1,%s)""",
                (self.generation, self.model, self.dimension, self.chunk_strategy),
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

    async def related(self, seeds: list[str], ids: list[str]) -> dict[str, dict[str, float]]:
        """동일 세대의 공고별 평균 벡터를 비교하고 자기 자신과 영벡터는 제외한다."""

        def read() -> dict[str, dict[str, float]]:
            with self._connect() as conn:
                conn.execute("SET TRANSACTION READ ONLY")
                conn.execute("SET LOCAL statement_timeout = '2500ms'")
                if self._generation_identity(conn) != self.identity:
                    raise ValueError("index mismatch")
                rows = conn.execute(
                    """WITH docs AS MATERIALIZED (
                    SELECT detail_id, avg(embedding) AS vec FROM rag_chunks
                    WHERE generation=%s AND detail_id=ANY(%s) GROUP BY detail_id)
                    SELECT a.detail_id,b.detail_id,1-(a.vec <=> b.vec)
                    FROM docs a JOIN docs b ON a.detail_id<>b.detail_id
                    WHERE a.detail_id=ANY(%s) AND b.detail_id=ANY(%s)""",
                    (self.generation, ids + seeds, ids, seeds),
                ).fetchall()
                result: dict[str, dict[str, float]] = {}
                for target, seed, value in rows:
                    if value is not None and math.isfinite(value):
                        result.setdefault(target, {})[seed] = float(value)
                return result

        try:
            return await asyncio.to_thread(read)
        except Exception:
            raise AISearchUnavailableError("공고 벡터 비교에 실패했습니다.") from None

    async def similarities(
        self, vectors: dict[str, list[float]], ids: list[str]
    ) -> dict[str, dict[str, float]]:
        """요청 공고에 한정해 관심사별 최대 청크 유사도를 읽는다."""

        def read():
            with self._connect() as connection:
                connection.execute("SET TRANSACTION READ ONLY")
                metadata = self._generation_identity(connection)
                if metadata != self.identity:
                    raise ValueError("index generation not ready or model/chunking mismatch")
                result: dict[str, dict[str, float]] = {}
                for interest, vector in vectors.items():
                    rows = connection.execute(
                        """SELECT detail_id, MAX(1 - (embedding <=> %s::vector))
                           FROM rag_chunks WHERE generation=%s AND detail_id=ANY(%s)
                           GROUP BY detail_id""",
                        (self._vector(vector), self.generation, ids),
                    ).fetchall()
                    for detail_id, similarity in rows:
                        if math.isfinite(similarity):
                            result.setdefault(detail_id, {})[interest] = float(similarity)
                return result

        try:
            return await asyncio.to_thread(read)
        except Exception:
            raise AISearchUnavailableError("관심사 비교 색인에 연결하지 못했습니다.") from None

    def _search_within(self, vector: list[float], limit: int, ids: list[str]) -> list[str]:
        """정해진 공고 안에서 가까운 순. **전부 비교한다.**

        근사 색인은 가까운 청크를 먼저 뽑고 조건으로 거르므로, 조건에 맞는 공고가 드물면 자리가
        비어 돌아온다. 모집 중인 공고는 몇천 건이라 모두 비교해도 수십 ms다.
        """
        with self._connect() as connection:
            connection.read_only = True
            if self._generation_identity(connection) != self.identity:
                raise ValueError("index generation not ready or model/chunking mismatch")
            connection.execute("SELECT set_config('jit', 'off', true)")
            rows = connection.execute(
                """SELECT detail_id FROM rag_chunks WHERE generation=%s AND detail_id=ANY(%s)
                   GROUP BY detail_id ORDER BY MIN(embedding <=> %s::vector), detail_id LIMIT %s""",
                (self.generation, ids, self._vector(vector), limit),
            ).fetchall()
        return [row[0] for row in rows]

    async def search(
        self, vector: list[float], limit: int, within: list[str] | None = None
    ) -> list[SearchCandidate]:
        def read():
            if within is not None:
                # 번호만 준다. 본문은 부르는 쪽이 원장에서 읽는다.
                found = self._search_within(vector, limit, within) if within else []
                return [SearchCandidate(detail_id, {}, "") for detail_id in found]
            from psycopg import IsolationLevel, sql

            with self._connect() as connection:
                # 근접 청크 선택과 본문 조회 사이에 증분 교체가 일어나도 같은 버전을 읽는다.
                connection.isolation_level = IsolationLevel.REPEATABLE_READ
                connection.read_only = True
                metadata = self._generation_identity(connection)
                if metadata != self.identity:
                    raise ValueError("index generation not ready or model/chunking mismatch")
                # 세대별 부분 인덱스를 generic prepared plan에서도 사용할 수 있게 값을 고정한다.
                # ef_search가 청크 후보 수보다 작으면 HNSW가 요청한 수를 채우지 못한다.
                # 제한된 메모리에서 planner가 벡터의 외부 저장 I/O 비용을 과소평가한다.
                # 이 트랜잭션만 정렬 없는 인덱스 경로를 우선하며, 인덱스가 없어도 조회는 가능하다.
                connection.execute(
                    """SELECT set_config('hnsw.ef_search', %s, true),
                        set_config('enable_seqscan', 'off', true),
                        set_config('enable_sort', 'off', true),
                        set_config('jit', 'off', true)""",
                    (str(min(1000, max(800, limit * 4))),),
                )
                rows = connection.execute(
                    sql.SQL("""SELECT chunk_id, detail_id FROM rag_chunks WHERE generation={}
                       ORDER BY embedding::vector({}) <=> %s::vector LIMIT %s""").format(
                        sql.Literal(self.generation), sql.Literal(self.dimension)
                    ),
                    (self._vector(vector), limit * 4),
                ).fetchall()
                # 탐색 폭·순위는 유지하고 최종 공고의 첫 청크만 역직렬화한다.
                # 기존 경로는 버릴 청크의 원문까지 모두 전송·해석했다.
                first_chunks: dict[str, str] = {}
                for chunk_id, detail_id in rows:
                    first_chunks.setdefault(detail_id, chunk_id)
                chosen = list(first_chunks.items())[:limit]
                if not chosen:
                    return []
                payloads = dict(
                    connection.execute(
                        "SELECT chunk_id, candidate FROM rag_chunks "
                        "WHERE generation=%s AND chunk_id=ANY(%s)",
                        (self.generation, [chunk_id for _, chunk_id in chosen]),
                    ).fetchall()
                )
                adapter = TypeAdapter(SearchCandidate)
                result = []
                for detail_id, chunk_id in chosen:
                    candidate = adapter.validate_python(payloads[chunk_id])
                    if candidate.detail_id != detail_id:
                        raise ValueError("indexed candidate identity mismatch")
                    result.append(candidate)
                return result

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
        """다음에 처리할 작업. 색인에 아직 없는 공고를 먼저, 그 안에서는 최근 변경부터 고른다.

        오래된 순으로 처리하면 기존 공고를 한꺼번에 고친 뒤 하루 한도를 그 재색인이 모두 쓰고,
        새 공고는 밀린 양이 끝날 때까지 벡터 검색에 나오지 않는다. 이미 색인된 공고는 이전
        벡터로 계속 검색되므로 나중에 처리해도 된다."""
        with self._connect() as c:
            # 대량 변경 직후 큐 정렬은 온라인 검색의 5초 제한과 분리한다.
            c.execute("SET LOCAL statement_timeout = '30s'")
            rows = c.execute(
                """SELECT detail_id,revision FROM rag_sync_jobs j WHERE generation=%s
                AND state='pending' AND available_at<=now()
                ORDER BY EXISTS(SELECT 1 FROM rag_chunks k WHERE k.generation=j.generation
                    AND k.detail_id=j.detail_id), revision DESC LIMIT %s""",
                (self.generation, limit),
            ).fetchall()
            return [{"detail_id": i, "revision": r} for i, r in rows]

    def indexed_pending(self, limit: int) -> list[dict]:
        """기존 색인 중 처리 가능 시각이 오래된 순으로 조회해 연기한 공고의 반복 검사를 줄인다."""
        with self._connect() as c:
            # 대량 변경 직후 큐 정렬은 온라인 검색의 5초 제한과 분리한다.
            c.execute("SET LOCAL statement_timeout = '30s'")
            rows = c.execute(
                """SELECT detail_id, revision FROM rag_sync_jobs j WHERE generation=%s
                AND state='pending' AND available_at<=now()
                AND EXISTS(SELECT 1 FROM rag_chunks k WHERE k.generation=j.generation
                    AND k.detail_id=j.detail_id) ORDER BY available_at, revision DESC LIMIT %s""",
                (self.generation, limit),
            ).fetchall()
            return [{"detail_id": i, "revision": r} for i, r in rows]

    def vector_states(self, ids: list[str], day: str) -> tuple[dict[str, str], int]:
        """청크가 하나라도 있으면 재색인 대기 중에도 검색 가능으로 분류한다."""
        with self._connect() as c:
            c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            c.execute("SET LOCAL statement_timeout = '20s'")
            if self._generation_identity(c) != self.identity:
                raise ValueError("index mismatch")
            states = {}
            for start in range(0, len(ids), 2000):
                batch = ids[start : start + 2000]
                states.update(
                    c.execute(
                        "SELECT detail_id,state FROM rag_sync_jobs WHERE generation=%s AND detail_id=ANY(%s)",
                        (self.generation, batch),
                    ).fetchall()
                )
                states.update(
                    c.execute(
                        "SELECT DISTINCT detail_id,'indexed' FROM rag_chunks WHERE generation=%s AND detail_id=ANY(%s)",
                        (self.generation, batch),
                    ).fetchall()
                )
            used = c.execute(
                "SELECT used FROM rag_sync_budget WHERE generation=%s AND day=%s",
                (self.generation, day),
            ).fetchone()
            return states, used[0] if used else 0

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

    def skip_closed(self, job: dict) -> None:
        """지난 공고 검색용 벡터를 보존하고 확인한 변경 회차만 완료한다."""
        with self._connect() as c:
            if self._generation_identity(c) != self.identity:
                raise ValueError("active generation mismatch")
            c.execute(
                """UPDATE rag_sync_jobs SET state='done',error=NULL WHERE generation=%s
                AND detail_id=%s AND revision=%s AND state='pending'""",
                (self.generation, job["detail_id"], job["revision"]),
            )

    def finish(self, job: dict, records: list[tuple[str, SearchCandidate, list[float]]]) -> None:
        """공고 하나의 청크 교체·삭제와 작업 완료를 한 트랜잭션으로 처리한다."""
        for _, candidate, vector in records:
            if candidate.detail_id != job["detail_id"]:
                raise ValueError("job/document mismatch")
            self._vector(vector)
        with self._connect() as c:
            active = self._generation_identity(c)
            if active != self.identity:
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

    #: 이 횟수에 이르면 더 집어 들지 않는다(`state='dead'`).
    #:
    #: 조건을 두 곳에 적지 않는다 — SQL의 `attempts>=4`와 파이썬의 판정이 갈리면 **포기한 것을
    #: 포기하지 않았다고 보고한다.** 아래 한 곳에서 계산해 쓴다.
    GIVE_UP_AFTER = 4

    def fail(self, job: dict, reason: str, stage: str) -> bool:
        """실패를 기록하고, **이 실패로 그 작업을 포기했는지** 돌려준다."""
        with self._connect() as c:
            row = c.execute(
                """WITH failed AS (UPDATE rag_sync_jobs SET attempts=attempts+1,
                state=CASE WHEN attempts>=4 THEN 'dead' ELSE 'pending' END,
                available_at=now()+make_interval(secs=>LEAST(3600,60*power(2,attempts)::integer)),
                error=%s WHERE generation=%s AND detail_id=%s AND revision=%s
                RETURNING generation,detail_id,revision,attempts)
                INSERT INTO rag_sync_failures(generation,detail_id,revision,attempt,stage,error_type)
                SELECT generation,detail_id,revision,attempts,%s,%s FROM failed
                RETURNING attempt""",
                (
                    reason[:100],
                    self.generation,
                    job["detail_id"],
                    job["revision"],
                    stage,
                    reason[:100],
                ),
            ).fetchone()
            # `attempts`는 이미 올라간 값이다 — SQL이 옛 값으로 `>= GIVE_UP_AFTER`를 보므로
            # 포기한 경우의 새 값은 그보다 하나 크다.
            return bool(row) and row[0] > self.GIVE_UP_AFTER

    def defer(self, job: dict) -> None:
        with self._connect() as c:
            c.execute(
                """UPDATE rag_sync_jobs SET available_at=now()+interval '1 hour'
                WHERE generation=%s AND detail_id=%s AND revision=%s""",
                (self.generation, job["detail_id"], job["revision"]),
            )
