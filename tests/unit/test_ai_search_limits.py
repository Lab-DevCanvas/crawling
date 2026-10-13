"""검색 동시 실행·공용 한도·공급자 제한의 구별과 슬롯 반환을 검증한다."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from src.api.services.ai_search_service import SearchAdmission
from src.core.types.ai_search import SearchCommand
from src.shared.errors.ai_search import (
    AIProviderError,
    AIProviderLimitError,
    AISearchBusyError,
    AISearchDailyLimitError,
    AISearchRateLimitError,
)
from tests.unit.test_ai_search import Backend, service


@pytest.mark.anyio
async def test_ten_inflight_requests_and_eleventh_rejection():
    backend = Backend()
    search = service(backend)
    search.admission = SearchAdmission(100, 100, 10)
    release = asyncio.Event()

    async def interpret(*args):
        await release.wait()
        return backend.intent

    backend.interpret = interpret
    tasks = [asyncio.create_task(search.search(SearchCommand("추천"))) for _ in range(10)]
    await asyncio.sleep(0)
    assert search.admission.active == 10
    try:
        with pytest.raises(AISearchBusyError, match="현재 검색 요청이 많습니다"):
            await search.search(SearchCommand("초과"))
        assert search.admission.used == 10
    finally:
        release.set()
        await asyncio.gather(*tasks)
    assert search.admission.active == 0
    await search.search(SearchCommand("다음"))


def test_rate_and_daily_limits_are_distinct_and_reset(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr("src.api.services.ai_search_service.time.monotonic", lambda: clock[0])
    admission = SearchAdmission(1, 2, 10)
    admission.enter("2026-10-13")
    admission.leave()
    with pytest.raises(AISearchRateLimitError):
        admission.enter("2026-10-13")
    clock[0] = 61
    admission.enter("2026-10-13")
    admission.leave()
    with pytest.raises(AISearchDailyLimitError, match="서비스 전체"):
        admission.enter("2026-10-13")
    clock[0] = 122
    admission.enter("2026-10-14")
    assert admission.used == 1
    admission.leave()


@pytest.mark.parametrize("stage", ["interpret", "embedding", "relevance", "ranking", "generate"])
@pytest.mark.anyio
async def test_provider_quota_is_never_reported_as_user_limit(stage):
    backend = Backend()
    search = service(backend)
    failure = AsyncMock(side_effect=AIProviderError("internal provider detail", status_code=429))
    if stage in ("interpret", "generate"):
        setattr(backend, stage, failure)
    elif stage == "embedding":
        search.embedding = AsyncMock()
        search.embedding.embed = failure
        search.vector = AsyncMock()
    elif stage == "relevance":
        search.relevance = AsyncMock()
        search.relevance.select_relevant = failure
    else:
        search.reranker = AsyncMock()
        search.reranker.rerank = failure
    with pytest.raises(AIProviderLimitError) as error:
        await search.search(SearchCommand("추천"))
    assert error.value.code == "AI_PROVIDER_LIMIT"
    assert error.value.http_status == 503
    assert "internal" not in str(error.value)
    assert search.admission.active == 0


@pytest.mark.anyio
async def test_cancelled_request_releases_slot():
    backend = Backend()
    backend.interpret = AsyncMock(side_effect=asyncio.CancelledError())
    search = service(backend)
    with pytest.raises(asyncio.CancelledError):
        await search.search(SearchCommand("추천"))
    assert search.admission.active == 0


@pytest.fixture
def anyio_backend():
    return "asyncio"
