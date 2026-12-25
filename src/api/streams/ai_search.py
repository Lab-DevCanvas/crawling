"""SSE 전송 수명과 직렬화. 연결 종료 시 검색 태스크를 취소하고 자원을 회수한다."""

import asyncio
from collections.abc import Callable
from contextlib import suppress
from uuid import uuid4

from starlette.responses import StreamingResponse

from src.api.errors.handlers import search_stream_error
from src.api.presenters.ai_search_presenter import to_search_response
from src.api.schemas.ai_search import AISearchProgress
from src.api.services.ai_search_service import AISearchService
from src.core.types.ai_search import SearchCommand


def search_stream(
    service: AISearchService,
    command: SearchCommand,
    request_id: str | None = None,
    *,
    on_error: Callable[[Exception], object] | None = None,
) -> StreamingResponse:
    """`on_error`는 검색이 터졌거나 공급자 없이 답했을 때 한 번 불린다. 응답이 이미 시작돼 중앙 핸들러가 보지 못하는
    오류를 부르는 쪽이 남기기 위한 것이다."""
    request_id = request_id or str(uuid4())

    async def events():
        queue: asyncio.Queue[tuple[str, str]] = asyncio.Queue(maxsize=8)

        def progress(stage: str) -> None:
            payload = AISearchProgress.model_validate({"stage": stage, "request_id": request_id})
            queue.put_nowait(("progress", payload.model_dump_json()))

        async def produce():
            try:
                result = await service.search(command, progress=progress, request_id=request_id)
                if on_error is not None and result.fault is not None:
                    on_error(result.fault)
                await queue.put(("result", to_search_response(result).model_dump_json()))
            except Exception as exc:
                if on_error is not None:
                    on_error(exc)
                payload = search_stream_error(exc).model_copy(update={"request_id": request_id})
                await queue.put(("error", payload.model_dump_json()))

        task = asyncio.create_task(produce())
        try:
            while True:
                try:
                    event, payload = await asyncio.wait_for(queue.get(), timeout=10)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield f"event: {event}\ndata: {payload}\n\n"
                if event in {"result", "error"}:
                    return
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
