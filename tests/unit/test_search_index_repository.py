"""pgvector 로컬 통합 검증. 명시적인 로컬 DSN이 있을 때만 독립 세대를 사용한다."""

import asyncio
from urllib.parse import urlparse
from uuid import uuid4

import pytest
from psycopg.errors import UniqueViolation

from src.infra.repositories.search_index_repository import SearchIndexRepository
from src.shared.config import get_settings
from src.shared.config.variants import CHUNK_STRATEGY_CHAR
from src.shared.errors.ai_search import AISearchUnavailableError
from tests.unit.test_ai_search import candidate


def test_vector_input_rejected_before_connect():
    with pytest.raises(ValueError):
        SearchIndexRepository("", "test", "model", 0, CHUNK_STRATEGY_CHAR)
    repository = SearchIndexRepository("", "test", "model", 2, CHUNK_STRATEGY_CHAR)
    with pytest.raises(ValueError):
        repository.replace([("a", candidate(), [float("nan"), 1])])


@pytest.mark.real_db
def test_local_generation_atomicity_reuse_and_contract():
    dsn = get_settings().ai_postgres_dsn
    if not dsn or urlparse(dsn).hostname not in ("localhost", "127.0.0.1"):
        pytest.skip("로컬 AI_POSTGRES_DSN 설정 필요")
    generation = "test-" + uuid4().hex
    repository = SearchIndexRepository(dsn, generation, "test-model", 2, CHUNK_STRATEGY_CHAR)
    repository.initialize()
    try:
        assert repository.cached_embeddings() == {}
        repository.checkpoint("pending", [0.5, 0.5])
        resumed = SearchIndexRepository(dsn, generation, "test-model", 2, CHUNK_STRATEGY_CHAR)
        assert resumed.cached_embeddings() == {"pending": [0.5, 0.5]}
        other = SearchIndexRepository(dsn, generation, "other-model", 2, CHUNK_STRATEGY_CHAR)
        assert other.cached_embeddings() == {}
        repository.replace([("a", candidate("a"), [1.0, 0.0]), ("b", candidate("b"), [0.0, 1.0])])
        assert repository.cached_embeddings()["a"] == [1.0, 0.0]
        assert repository.cached_embeddings(["a", "pending", "missing"]) == {
            "a": [1.0, 0.0],
            "pending": [0.5, 0.5],
        }
        results = asyncio.run(repository.search([1.0, 0.0], 2))
        assert [c.detail_id for c in results] == ["a", "b"]
        scoped = asyncio.run(repository.search([1.0, 0.0], 2, ["b", "missing"]))
        assert [c.detail_id for c in scoped] == ["b"]
        # Duplicate keys fail inside the transaction; the previous generation survives.
        with pytest.raises(UniqueViolation):
            repository.replace([("dup", candidate(), [1.0, 0.0]), ("dup", candidate(), [0.0, 1.0])])
        assert set(repository.cached_embeddings()) == {"a", "b", "pending"}
        different = SearchIndexRepository(dsn, generation, "other-model", 2, CHUNK_STRATEGY_CHAR)
        with pytest.raises(ValueError):
            different.cached_embeddings()
        with pytest.raises(AISearchUnavailableError):
            asyncio.run(different.search([1.0, 0.0], 2))
    finally:
        with repository._connect() as connection:
            connection.execute("DELETE FROM rag_generations WHERE generation=%s", (generation,))
            connection.execute("DELETE FROM rag_embedding_cache WHERE generation=%s", (generation,))


@pytest.mark.real_db
def test_sync_queue_atomic_replace_delete_budget_and_retry():
    dsn = get_settings().ai_postgres_dsn
    if not dsn or urlparse(dsn).hostname not in ("localhost", "127.0.0.1"):
        pytest.skip("로컬 DSN 필요")
    generation = "sync-test-" + uuid4().hex
    r = SearchIndexRepository(dsn, generation, "test-model", 2, CHUNK_STRATEGY_CHAR)
    r.initialize_sync()
    try:
        r.replace(
            [("initial-a", candidate("a"), [1.0, 0.0]), ("initial-b", candidate("b"), [0.0, 1.0])]
        )
        assert r.cursor() == 0
        r.ingest([])
        r.ingest([{"detail_id": "a", "revision": 1}])
        assert r.cursor() == 1
        job = r.pending(5)[0]
        r.fail(job, "AIProviderError:429", "embedding")
        assert r.pending(5) == []
        r.ingest([{"detail_id": "a", "revision": 1}])
        assert r.pending(5) == []  # 같은 이벤트 재전달은 backoff를 초기화하지 않음
        r.ingest([{"detail_id": "a", "revision": 2}])
        newer = r.pending(5)[0]
        r.finish(job, [])  # 오래된 작업이 새 작업을 지울 수 없음
        assert len(asyncio.run(r.search([1.0, 0.0], 5))) == 2
        with pytest.raises(UniqueViolation):
            r.finish(
                newer, [("dup", candidate("a"), [1.0, 0.0]), ("dup", candidate("a"), [1.0, 0.0])]
            )
        assert r.pending(5) == [newer]
        r.finish(newer, [("updated", candidate("a"), [0.8, 0.2])])
        assert r.pending(5) == []
        r.fail(job, "StaleFailure", "finish")
        with r._connect() as connection:
            failures = connection.execute(
                "SELECT revision,attempt,stage,error_type FROM rag_sync_failures WHERE generation=%s",
                (generation,),
            ).fetchall()
        assert failures == [(1, 1, "embedding", "AIProviderError:429")]
        assert {c.detail_id for c in asyncio.run(r.search([1.0, 0.0], 5))} == {"a", "b"}
        r.ingest(
            [
                {"detail_id": "new-old", "revision": 3},
                {"detail_id": "b", "revision": 4},
                {"detail_id": "new-recent", "revision": 5},
            ]
        )
        # 색인에 없는 공고가 먼저이고, 그 안에서는 최근 변경이 먼저다.
        assert [job["detail_id"] for job in r.pending(5)] == ["new-recent", "new-old", "b"]
        for job in r.pending(5):
            if job["detail_id"] != "b":
                r.finish(job, [])
        r.finish(r.pending(5)[0], [("b-again", candidate("b"), [0.0, 1.0])])
        r.ingest([{"detail_id": "a", "revision": 6}])
        r.finish(r.pending(5)[0], [])
        assert [c.detail_id for c in asyncio.run(r.search([1.0, 0.0], 5))] == ["b"]
        assert not r.reserve("2026-10-06", 0)
        assert r.reserve("2026-10-06", 1)
        assert not r.reserve("2026-10-06", 1)
        assert r.reserve("2026-10-07", 1)
        r.ingest([{"detail_id": "a", "revision": 7}])
        r.defer(r.pending(5)[0])
        assert r.pending(5) == []
    finally:
        with r._connect() as c:
            for table in (
                "rag_sync_failures",
                "rag_sync_jobs",
                "rag_sync_cursor",
                "rag_sync_budget",
                "rag_generations",
                "rag_embedding_cache",
            ):
                from psycopg import sql

                c.execute(
                    sql.SQL("DELETE FROM {} WHERE generation=%s").format(sql.Identifier(table)),
                    (generation,),
                )
