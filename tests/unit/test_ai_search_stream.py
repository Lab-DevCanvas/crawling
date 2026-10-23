"""스트림 종료·예외의 자원 회수와 비밀값 비노출 검증."""

import asyncio

from src.api.streams.ai_search import search_stream
from src.core.types.ai_search import SearchCommand
from tests.unit.test_ai_search import Backend, service


def test_disconnect_cancels_search_and_releases_admission():
    async def run():
        backend = Backend()
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def interpret(*args):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        backend.interpret = interpret
        s = service(backend)
        response = search_stream(s, SearchCommand("추천"))
        iterator = response.body_iterator
        assert "interpreting" in await anext(iterator)
        await started.wait()
        assert s.admission.active == 1
        await iterator.aclose()
        assert cancelled.is_set()
        assert s.admission.active == 0

    asyncio.run(run())


def test_unknown_error_is_sanitized():
    async def run():
        class Broken:
            async def search(self, *args, **kwargs):
                raise RuntimeError("secret database password")

        response = search_stream(Broken(), SearchCommand("추천"))
        output = "".join([part async for part in response.body_iterator])
        assert "INTERNAL_ERROR" in output
        assert "secret" not in output

    asyncio.run(run())
