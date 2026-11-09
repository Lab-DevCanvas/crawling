"""영속 캐시 적중·동시 생성 잠금·모델 불일치 시 외부 호출 여부를 고정한다."""

import asyncio
import json
from unittest.mock import MagicMock

import pytest

from src.infra.repositories.interest_embedding_cache import InterestEmbeddingCache
from src.shared.errors.ai_search import AISearchBusyError, AISearchLimitError


def build(rows):
    connection = MagicMock()
    connection.execute.side_effect = [MagicMock(fetchone=lambda row=row: row) for row in rows]
    index = MagicMock(generation="g", model="m", dimension=2)
    index._connect.return_value.__enter__.return_value = connection
    index._vector.side_effect = json.dumps
    calls = []

    class Embedding:
        async def embed(self, text):
            calls.append(text)
            return [0.6, 0.8]

    return InterestEmbeddingCache(index, Embedding()), calls, connection


def test_hit_never_calls_provider():
    cache, calls, _ = build([("m", 2), ("[0.6,0.8]",)])
    assert asyncio.run(cache.interest_embedding("관심 분야: 로봇")) == [0.6, 0.8]
    assert calls == []


def test_miss_stores_only_hash_and_vector():
    cache, calls, connection = build([("m", 2), None, (True,), None, (0,), None])
    assert asyncio.run(cache.interest_embedding("관심 분야: 로봇")) == [0.6, 0.8]
    assert calls == ["관심 분야: 로봇"]
    sql, params = connection.execute.call_args.args
    assert "INSERT INTO" in sql
    assert params[3].startswith("interest-query-v1:")
    assert "로봇" not in str(connection.execute.call_args_list)


@pytest.mark.parametrize(
    "rows,error",
    [
        ([("other", 2)], ValueError),
        ([("m", 2), None, (False,)], AISearchBusyError),
        ([("m", 2), None, (True,), None, (1000,)], AISearchLimitError),
    ],
)
def test_model_lock_and_capacity_fail_before_provider(rows, error):
    cache, calls, _ = build(rows)
    with pytest.raises(error):
        asyncio.run(cache.interest_embedding("관심 분야: 로봇"))
    assert calls == []


def test_recheck_after_lock_reuses_other_workers_result():
    cache, calls, _ = build([("m", 2), None, (True,), ("[0.6,0.8]",)])
    assert asyncio.run(cache.interest_embedding("관심 분야: 로봇")) == [0.6, 0.8]
    assert calls == []


def test_provider_failure_leaves_no_cached_vector():
    cache, _, connection = build([("m", 2), None, (True,), None, (0,)])

    class FailingEmbedding:
        async def embed(self, text):
            raise RuntimeError("temporary failure")

    cache.embedding = FailingEmbedding()
    with pytest.raises(RuntimeError):
        asyncio.run(cache.interest_embedding("관심 분야: 로봇"))
    assert all("INSERT INTO" not in call.args[0] for call in connection.execute.call_args_list)
