"""색인 저장소의 세대 격리·최신 작업 보호·공고 단위 교체를 DB 경계에서 검증한다."""

import asyncio
import threading
from dataclasses import asdict
from unittest.mock import MagicMock

import pytest

from src.core.types.ai_search import SearchCandidate
from src.infra.repositories.search_index_repository import SearchIndexRepository
from src.shared.config.variants import CHUNK_STRATEGY_CHAR
from src.shared.errors.ai_search import AISearchUnavailableError

#: 세대 행이 들고 있는 "이 벡터가 무엇인가" — 모델·차원·청킹 전략. 저장소가 이 셋을 모두
#: 견주므로, 하나만 다른 행을 흘려보내면 전략이 섞인 세대가 검색에 노출된다.
IDENTITY = ("model", 2, CHUNK_STRATEGY_CHAR)


def repository(monkeypatch, rows):
    repo = SearchIndexRepository("unused", "generation", "model", 2, CHUNK_STRATEGY_CHAR)
    connection = MagicMock()
    connection.__enter__.return_value = connection
    cursor = MagicMock()
    cursor.__enter__.return_value = cursor
    connection.cursor.return_value = cursor
    connection.execute.side_effect = [
        MagicMock(**{"fetchone.return_value": one, "fetchall.return_value": many})
        for one, many in rows
    ]
    monkeypatch.setattr(repo, "_connect", lambda: connection)
    return repo, connection


def test_cache_combines_checkpoint_and_completed_vectors_and_blocks_other_models(monkeypatch):
    repo, connection = repository(
        monkeypatch, [((*IDENTITY,), []), (None, [("a", "[1, 0]")]), (None, [("b", "[0, 1]")])]
    )
    assert repo.cached_embeddings() == {"a": [1, 0], "b": [0, 1]}
    assert connection.execute.call_args_list[-1].args[1] == ("generation", "model", 2)
    repo, connection = repository(monkeypatch, [(("other", 2, CHUNK_STRATEGY_CHAR), [])])
    with pytest.raises(ValueError):
        repo.cached_embeddings()
    assert connection.execute.call_count == 1


def test_replace_validates_before_deleting_and_serializes_candidate(monkeypatch):
    candidate = SearchCandidate("id", {"title": "공고"}, "version")
    repo, connection = repository(monkeypatch, [((*IDENTITY,), []), (None, []), (None, [])])
    with pytest.raises(ValueError):
        repo.replace([("chunk", candidate, [0, 0])])
    connection.execute.assert_not_called()
    repo.replace([("chunk", candidate, [1, 0])])
    stored = connection.cursor.return_value.executemany.call_args.args[1][0]
    assert stored[:3] == ("generation", "chunk", "id")
    assert '"version"' in stored[3]
    assert connection.__exit__.call_args.args == (None, None, None)


def test_search_collapses_chunks_and_enforces_active_generation(monkeypatch):
    a = SearchCandidate("a", {}, "v")
    b = SearchCandidate("b", {}, "v")
    repo, connection = repository(
        monkeypatch,
        [
            ((*IDENTITY,), []),
            (None, []),
            (None, [("a-best", "a"), ("a-second", "a"), ("b-best", "b"), ("c-best", "c")]),
            (None, [("b-best", asdict(b)), ("a-best", asdict(a))]),
        ],
    )
    assert asyncio.run(repo.search([1, 0], 2)) == [a, b]
    from psycopg import IsolationLevel

    assert connection.isolation_level == IsolationLevel.REPEATABLE_READ
    assert connection.read_only is True
    assert connection.execute.call_args.args[1] == ("generation", ["a-best", "b-best"])
    assert connection.execute.call_args_list[2].args[1] == ("[1, 0]", 8)
    query = connection.execute.call_args_list[2].args[0].as_string()
    assert "SELECT chunk_id, detail_id" in query
    assert "generation='generation'" in query
    assert "embedding::vector(2)" in query
    assert connection.execute.call_args_list[1].args[1] == ("800",)
    assert "set_config('enable_sort', 'off', true)" in connection.execute.call_args_list[1].args[0]
    assert "set_config('jit', 'off', true)" in connection.execute.call_args_list[1].args[0]
    repo, connection = repository(monkeypatch, [(("wrong", 2), [])])
    with pytest.raises(AISearchUnavailableError):
        asyncio.run(repo.search([1, 0], 2))
    assert connection.execute.call_count == 1


@pytest.mark.parametrize("valid", [True, False])
def test_vector_index_build_checks_validity_and_bounds_memory(monkeypatch, valid):
    repo, connection = repository(
        monkeypatch,
        [((*IDENTITY,), [])] + [(None, [])] * 5 + [((valid,), []), (None, [])],
    )
    if valid:
        assert repo.build_vector_index().startswith("rag_chunks_cosine_")
    else:
        with pytest.raises(ValueError, match="invalid"):
            repo.build_vector_index()
    statements = [call.args[0] for call in connection.execute.call_args_list]
    ddl = statements[5].as_string()
    assert "CONCURRENTLY IF NOT EXISTS" in ddl
    assert "embedding::vector(2)" in ddl
    assert "WHERE generation = 'generation'" in ddl
    assert "SET maintenance_work_mem = '32MB'" in statements
    assert connection.autocommit is True


def test_vector_index_rejects_wrong_generation_and_unsupported_dimension(monkeypatch):
    repo, connection = repository(monkeypatch, [(("wrong", 2), [])])
    with pytest.raises(ValueError, match="model/chunking mismatch"):
        repo.build_vector_index()
    assert connection.execute.call_count == 1
    repo.dimension = 3072
    connection.reset_mock()
    with pytest.raises(ValueError, match="2000"):
        repo.build_vector_index()
    connection.execute.assert_not_called()


@pytest.mark.parametrize("revision", [None, (1,), (2,)])
def test_finish_never_overwrites_a_newer_job(monkeypatch, revision):
    repo, connection = repository(
        monkeypatch, [((*IDENTITY,), []), (revision, []), (None, []), (None, []), (None, [])]
    )
    candidate = SearchCandidate("a", {}, "v")
    repo.finish({"detail_id": "a", "revision": 1}, [("chunk", candidate, [1, 0])])
    writes = [
        call.args[0]
        for call in connection.execute.call_args_list
        if not call.args[0].startswith("SELECT")
    ]
    assert bool(writes) is (revision == (1,))
    if writes:
        assert writes[0].startswith("DELETE FROM rag_chunks")
        assert "state='done'" in writes[-1]


def test_finish_rejects_cross_document_and_wrong_generation(monkeypatch):
    repo, connection = repository(monkeypatch, [(("wrong", 2), [])])
    with pytest.raises(ValueError):
        repo.finish(
            {"detail_id": "a", "revision": 1}, [("x", SearchCandidate("b", {}, "v"), [1, 0])]
        )
    connection.execute.assert_not_called()
    with pytest.raises(ValueError):
        repo.finish({"detail_id": "a", "revision": 1}, [])


def test_ingest_uses_max_cursor_and_generation_scoped_jobs(monkeypatch):
    repo, connection = repository(monkeypatch, [(None, [])] * 3)
    repo.ingest([])
    connection.execute.assert_not_called()
    repo.ingest([{"detail_id": "b", "revision": 7}, {"detail_id": "a", "revision": 4}])
    assert connection.execute.call_args.args[1] == ("generation", 7)
    assert "GREATEST" in connection.execute.call_args.args[0]
    assert "revision < excluded.revision" in connection.execute.call_args_list[0].args[0]


def test_pending_budget_and_cursor_contracts(monkeypatch):
    repo, connection = repository(
        monkeypatch,
        [(None, []), ((8,), []), (None, []), (None, [("a", 9)]), ((1,), []), (None, [])],
    )
    assert repo.cursor() == 0
    assert repo.cursor() == 8
    assert repo.pending(5) == [{"detail_id": "a", "revision": 9}]
    assert connection.execute.call_args_list[-2].args == ("SET LOCAL statement_timeout = '30s'",)
    assert not repo.reserve("2026-10-09", 0)
    assert repo.reserve("2026-10-09", 2)
    assert not repo.reserve("2026-10-09", 2)
    assert connection.execute.call_args.args[1] == ("generation", "2026-10-09", 2)


def test_retry_and_defer_target_only_the_current_revision(monkeypatch):
    repo, connection = repository(monkeypatch, [(None, []), (None, []), (None, [])])
    job = {"detail_id": "a", "revision": 7}
    repo.fail(job, "x" * 200, "embedding")
    assert connection.execute.call_args.args[1] == (
        "x" * 100,
        "generation",
        "a",
        7,
        "embedding",
        "x" * 100,
    )
    repo.defer(job)
    assert connection.execute.call_args.args[1] == ("generation", "a", 7)
    repo.checkpoint("chunk", [1, 0])
    assert connection.execute.call_args.args[1] == ("generation", "model", 2, "chunk", "[1, 0]")


def test_cache_selects_only_requested_keys_and_empty_list_does_not_connect(monkeypatch):
    repo, connection = repository(
        monkeypatch, [((*IDENTITY,), []), (None, [("a", "[1, 0]")]), (None, [])]
    )
    assert repo.cached_embeddings([]) == {}
    connection.execute.assert_not_called()
    assert repo.cached_embeddings(["a"]) == {"a": [1, 0]}
    for call in connection.execute.call_args_list[1:]:
        assert "chunk_id = ANY(%s)" in call.args[0]
        assert call.args[1][-1] == ["a"]


@pytest.mark.parametrize("recover", [True, False])
def test_cache_timeout_retries_are_bounded_and_do_not_log_exception_text(
    monkeypatch, caplog, recover
):
    from psycopg.errors import QueryCanceled

    repo = SearchIndexRepository("unused", "g", "m", 2, CHUNK_STRATEGY_CHAR)
    read = MagicMock(
        side_effect=[QueryCanceled("secret dsn")] * 2
        + ([{"a": [1, 0]}] if recover else [QueryCanceled("secret dsn")])
    )
    # **이 스레드가 쉰 것만 센다.** `...search_index_repository.time.sleep`에 꽂으면 그것은
    # 모듈 하나가 아니라 **공용 `time` 모듈**이라, 같은 프로세스의 배경 스레드가 쉰 것까지
    # 이 대역에 들어온다(저장소 드라이버의 감시 스레드가 0.5초씩 쉰다). 그러면 이 단언이
    # 저장소 접속 유무에 따라 되기도 하고 안 되기도 한다 — 실제로 CI에서 그렇게 깨졌다.
    waits: list[float] = []
    main = threading.main_thread()

    def spy(seconds: float) -> None:
        if threading.current_thread() is main:
            waits.append(seconds)

    monkeypatch.setattr(repo, "_cached_embeddings", read)
    monkeypatch.setattr("src.infra.repositories.search_index_repository.time.sleep", spy)
    if recover:
        assert repo.cached_embeddings(["a"]) == {"a": [1, 0]}
    else:
        with pytest.raises(QueryCanceled):
            repo.cached_embeddings(["a"])
    assert read.call_count == 3
    assert waits == [0.2, 0.4]
    assert "QueryCanceled" in caplog.text
    assert "secret dsn" not in caplog.text


def test_a_generation_cut_by_another_strategy_is_refused(monkeypatch):
    """모델·차원이 같아도 **자른 방식이 다르면 같은 공간의 벡터가 아니다.**

    이 대조가 없으면 전략을 바꿔 색인한 세대를 기존 조회가 그대로 읽는다 — 질의 벡터와 견줄 수
    없는 것을 견주면서 아무것도 실패하지 않는다. 읽기 경로 하나만 막으면 전략이 다른 청크가
    먼저 섞여 들어가므로, 쓰기 경로도 같은 대조를 한다.
    """
    candidate = SearchCandidate("id", {"title": "공고"}, "version")
    other = ("model", 2, "fields-v1")

    repo, _ = repository(monkeypatch, [(other, [])])
    with pytest.raises(ValueError, match="model or chunking changes"):
        repo.cached_embeddings()

    repo, _ = repository(monkeypatch, [(other, [])])
    with pytest.raises(ValueError, match="model or chunking changes"):
        repo.replace([("chunk", candidate, [1, 0])])

    repo, _ = repository(monkeypatch, [(other, [])])
    with pytest.raises(AISearchUnavailableError):
        asyncio.run(repo.search([1.0, 0.0], 2))


def test_replace_writes_the_strategy_it_was_built_with(monkeypatch):
    """세대 행에 전략을 **적어 넣는 쪽**이 값을 넘기는지 본다.

    칸의 기본값을 지우지 않은 이유는 되돌리기다(옛 이미지로 롤백하면 그 쓰기가 값을 넘기지
    않는다). 그래서 "지금 쓰는 쪽은 값을 넘긴다"를 기계가 지킨다 — 그러지 않으면 전략을 바꿔
    색인한 세대가 기본값으로 적히고, 대조는 통과한다.
    """
    candidate = SearchCandidate("id", {}, "version")
    repo = SearchIndexRepository("unused", "generation", "model", 2, "fields-v1")
    connection = MagicMock()
    connection.__enter__.return_value = connection
    cursor = MagicMock()
    cursor.__enter__.return_value = cursor
    connection.cursor.return_value = cursor
    connection.execute.return_value = MagicMock(**{"fetchone.return_value": None})
    monkeypatch.setattr(repo, "_connect", lambda: connection)

    repo.replace([("chunk", candidate, [1, 0])])

    inserts = [
        call.args
        for call in connection.execute.call_args_list
        if "INSERT INTO rag_generations" in call.args[0]
    ]
    assert len(inserts) == 1
    assert inserts[0][1] == ("generation", "model", 2, "fields-v1")


def test_empty_neighbors_do_not_fetch_payloads(monkeypatch):
    repo, connection = repository(monkeypatch, [(IDENTITY, []), (None, []), (None, [])])
    assert asyncio.run(repo.search([1, 0], 2)) == []
    assert connection.execute.call_count == 3


@pytest.mark.parametrize("payloads", [[], [("chunk", asdict(SearchCandidate("foreign", {}, "v")))]])
def test_missing_or_mismatched_payload_is_not_returned(monkeypatch, payloads):
    repo, _ = repository(
        monkeypatch, [(IDENTITY, []), (None, []), (None, [("chunk", "expected")]), (None, payloads)]
    )
    with pytest.raises(AISearchUnavailableError):
        asyncio.run(repo.search([1, 0], 2))


@pytest.mark.parametrize("index,warmed", [(None, 0), ((123, True), 10), ((123, False), None)])
def test_warming_only_reads_valid_active_index(monkeypatch, index, warmed):
    repo, connection = repository(
        monkeypatch, [(None, []), (index, []), (None, []), (None, []), ((10,), [])]
    )
    if warmed is None:
        with pytest.raises(ValueError, match="invalid"):
            repo.warm_vector_index()
    else:
        assert repo.warm_vector_index() == warmed
    assert connection.execute.call_args_list[1].args[1] == (repo.vector_index_name,)
    if warmed:
        assert connection.execute.call_args.args[1] == (123,)
    else:
        assert connection.execute.call_count == 2


def test_cache_only_scan_rotates_deferred_jobs(monkeypatch):
    repo, connection = repository(monkeypatch, [(None, []), (None, [("a", 9)])])
    assert repo.indexed_pending(5) == [{"detail_id": "a", "revision": 9}]
    assert connection.execute.call_args_list[-2].args == ("SET LOCAL statement_timeout = '30s'",)
    sql, params = connection.execute.call_args.args
    assert "available_at<=now()" in sql
    assert "ORDER BY available_at, revision DESC" in sql
    assert params == ("generation", 5)


def test_skip_closed_only_updates_matching_revision(monkeypatch):
    repo, connection = repository(monkeypatch, [(IDENTITY, []), (None, [])])
    repo.skip_closed({"detail_id": "a", "revision": 8})
    assert connection.execute.call_count == 2
    sql, args = connection.execute.call_args.args
    assert "UPDATE rag_sync_jobs" in sql and "revision=%s" in sql and "state='pending'" in sql
    assert args == ("generation", "a", 8)
