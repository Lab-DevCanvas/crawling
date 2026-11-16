"""요청 범위 실행 기록. 외부 오류 원문·비밀값을 제외하고 저장 실패는 검색에서 격리한다."""

import asyncio
import logging
import time
from contextvars import ContextVar
from datetime import datetime
from zoneinfo import ZoneInfo

from src.core.ports.search_trace import SearchTracePort
from src.core.types.ai_search import SearchTraceEvent
from src.shared.secret_scrub import scrub

logger = logging.getLogger("taco_infocroll.api")
active_trace: ContextVar["SearchTrace | None"] = ContextVar("search_trace", default=None)


def clean(value):
    """JSON으로 저장할 관측값만 제한된 크기로 남긴다. 예외 객체는 호출자가 넘기지 않는다."""
    if isinstance(value, str):
        return scrub(value)[:12000]
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value[:100]]
    return value


class SearchTrace:
    def __init__(
        self, request_id: str, store: SearchTracePort | None, conversation_id=None, message_id=None
    ):
        self.request_id, self.store = request_id, store
        self.conversation_id, self.message_id = conversation_id, message_id
        self.events: list[SearchTraceEvent] = []
        self.started = time.monotonic()
        self.stage = "admission"
        self.stage_starts: dict[str, float] = {}
        self.storage_status = "unavailable" if store is None else "stored"

    async def record(self, stage: str, status: str, data: dict | None = None, elapsed_ms=None):
        if status == "started":
            self.stage = stage
            self.stage_starts[stage] = time.monotonic()
        elif elapsed_ms is None and stage in self.stage_starts:
            elapsed_ms = (time.monotonic() - self.stage_starts[stage]) * 1000
        event = SearchTraceEvent(
            len(self.events),
            stage,
            status,
            datetime.now(ZoneInfo("Asia/Seoul")).isoformat(),
            elapsed_ms,
            clean(data or {}),
        )
        self.events.append(event)
        if self.store is None or self.storage_status == "failed":
            return
        try:
            async with asyncio.timeout(2.0):
                await self.store.append(
                    self.request_id,
                    event,
                    conversation_id=self.conversation_id,
                    message_id=self.message_id,
                )
        except Exception as exc:  # noqa: BLE001 - 진단 저장 장애가 검색을 깨뜨리지 않는다
            self.storage_status = "failed"
            logger.warning(
                "search_trace_write_failed request_id=%s error_type=%s",
                self.request_id,
                type(exc).__name__,
            )

    def payload(self) -> dict:
        return {"request_id": self.request_id}


async def record(stage: str, status: str, data: dict | None = None, elapsed_ms=None):
    trace = active_trace.get()
    if trace is not None:
        await trace.record(stage, status, data, elapsed_ms)
