"""
포기한 색인 작업이 **보이는지** 고정한다.

몇 번 실패한 작업은 더 집어 들지 않는다(`state='dead'`). 그런데 그 상태를 **읽는 곳이 하나도
없었다** — 그래서 포기된 공고는 영구히 미색인으로 남고 회차는 초록으로 끝났다. 기다려도, 더
돌려도 저절로 색인되지 않으므로 **사람이 손대야 하는 것**인데 아무도 몰랐다.

여기서 세 층을 고정한다: 저장소가 포기를 알려주는지, 서비스가 요약에 올리는지, 오케스트레이션이
사람에게 전할 말을 만드는지.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from scripts.orchestration.indexing import abandonment_reason, is_drained
from src.core.services.chunking import CharChunker
from src.core.services.search_sync import sync_once
from src.infra.repositories.search_index_repository import SearchIndexRepository
from src.shared.config.variants import CHUNK_STRATEGY_CHAR
from src.shared.errors.ai_search import AIProviderError

THRESHOLD = SearchIndexRepository.GIVE_UP_AFTER


# ---------------------------------------------------------------------------
# 저장소 — 포기했는지 알려준다
# ---------------------------------------------------------------------------
def _repository_returning(attempt: int) -> SearchIndexRepository:
    repository = SearchIndexRepository("unused", "generation", "model", 2, CHUNK_STRATEGY_CHAR)
    connection = MagicMock()
    connection.__enter__.return_value = connection
    connection.execute.return_value = MagicMock(**{"fetchone.return_value": (attempt,)})
    repository._connect = lambda: connection  # type: ignore[method-assign]
    return repository


@pytest.mark.parametrize("attempt", [1, THRESHOLD])
def test_a_failure_below_the_threshold_is_not_abandonment(attempt):
    """아직 다시 집어 들 작업을 포기라고 보고하면 **없는 사고를 알린다.**"""
    repository = _repository_returning(attempt)

    assert repository.fail({"detail_id": "d", "revision": 1}, "Boom", "embedding") is False


def test_a_failure_past_the_threshold_is_abandonment():
    repository = _repository_returning(THRESHOLD + 1)

    assert repository.fail({"detail_id": "d", "revision": 1}, "Boom", "embedding") is True


def test_the_threshold_is_declared_once():
    """SQL과 파이썬에 따로 적으면 갈리고, 그러면 **포기한 것을 아니라고 보고한다.**"""
    source = SearchIndexRepository.fail.__doc__ or ""
    assert source  # 판정 근거가 문서로 남아 있어야 한다

    import inspect

    body = inspect.getsource(SearchIndexRepository.fail)
    assert f"attempts>={THRESHOLD}" in body
    assert "GIVE_UP_AFTER" in body


# ---------------------------------------------------------------------------
# 서비스 — 요약에 올린다
# ---------------------------------------------------------------------------
class _Store:
    """포기를 보고하는 저장소 대역."""

    def __init__(self, *, abandons: bool) -> None:
        self._abandons = abandons

    def cursor(self) -> int:
        return 0

    def ingest(self, events) -> None:
        return None

    def pending(self, limit):
        return [{"detail_id": "d", "revision": 1}]

    def cached_embeddings(self, chunk_ids):
        return {}

    def checkpoint(self, chunk_id, vector) -> None:
        return None

    def finish(self, job, records) -> None:
        return None

    def fail(self, job, reason, stage) -> bool:
        return self._abandons

    def defer(self, job) -> None:
        return None


class _Events:
    def after(self, revision, limit):
        return []


class _BrokenReader:
    async def reload(self, detail_ids):
        raise RuntimeError("source unreachable")


def _round(*, abandons: bool) -> dict[str, int]:
    return asyncio.run(
        sync_once(
            _Events(),
            _Store(abandons=abandons),
            _BrokenReader(),
            MagicMock(),
            CharChunker(),
            limit=1,
        )
    )


def test_an_abandoned_job_is_counted():
    summary = _round(abandons=True)

    assert summary["abandoned"] == 1
    assert summary["failed"] == 1


def test_a_retryable_failure_is_not_counted_as_abandonment():
    """실패와 포기를 뭉치면 **손 쓸 곳이 사라진다** — 한쪽은 기다리면 되고 한쪽은 아니다."""
    summary = _round(abandons=False)

    assert summary["abandoned"] == 0
    assert summary["failed"] == 1


@pytest.mark.parametrize("status", [401, 402, 403])
def test_an_account_refusal_stops_the_round_without_spending_attempts(status):
    """계정이 거절되면 다음 공고도 실패한다. 공고별 시도 횟수를 쓰지 않고 회차를 멈춘다."""
    store = _Store(abandons=True)
    store.pending = lambda limit: [{"detail_id": i, "revision": 1} for i in "abc"]
    store.defer = MagicMock()
    reader = MagicMock()
    reader.reload = AsyncMock(side_effect=AIProviderError("거절", status_code=status))

    summary = asyncio.run(sync_once(_Events(), store, reader, MagicMock(), CharChunker()))

    store.defer.assert_called_once()
    assert (summary["failed"], summary["deferred"], summary["abandoned"]) == (1, 1, 0)
    assert summary["failure_kinds"]


# ---------------------------------------------------------------------------
# 오케스트레이션 — 사람에게 전할 말을 만든다
# ---------------------------------------------------------------------------
def test_abandonment_produces_a_message_for_a_person():
    reason = abandonment_reason({"abandoned": 3})

    assert "3건" in reason
    # 무엇을 해야 하는지가 없으면 받는 사람이 할 수 있는 일이 없다.
    assert "rag_sync_failures" in reason


def test_no_abandonment_says_nothing():
    """없는데 보내면 알림이 소음이 되고, 소음이 되면 사람이 보지 않는다."""
    assert abandonment_reason({"abandoned": 0}) == ""
    assert abandonment_reason({}) == ""


def test_abandonment_does_not_make_the_queue_look_unfinished():
    """포기한 작업은 다시 집지 않으므로 **큐에 남은 것이 아니다.**

    비었는지 판정에 섞으면 큐가 빈 뒤에도 회차를 계속 돌리고, 그 회차들은 아무 일도 하지 않는다.
    """
    drained = {"received": 0, "done": 0, "failed": 0, "deferred": 0, "abandoned": 5}

    assert is_drained(drained) is True
