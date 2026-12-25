"""요청 범위 실행 기록. 외부 오류 원문·비밀값을 제외하고 저장 실패는 검색에서 격리한다."""

import asyncio
import logging
import time
from contextvars import ContextVar
from datetime import datetime
from zoneinfo import ZoneInfo

from src.core.ports.search_stages import SearchCallRecorderPort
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
        self,
        request_id: str,
        store: SearchTracePort | None,
        conversation_id=None,
        message_id=None,
        call_recorder: SearchCallRecorderPort | None = None,
    ):
        self.request_id, self.store = request_id, store
        self.conversation_id, self.message_id = conversation_id, message_id
        #: 공급자 호출 시간을 평가 회차로 내보내는 자리. 운영 조립은 끼우지 않는다 —
        #: 끼우면 요청마다 메모리에 쌓이고, 그 쓸모는 한 회차 안에서만 있다.
        self.call_recorder = call_recorder
        self.events: list[SearchTraceEvent] = []
        #: 저장소에 담긴 이벤트 수. 이 뒤의 것이 아직 메모리에만 있다.
        self.saved = 0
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
        self._export_call(stage, elapsed_ms)

    async def flush(self) -> None:
        """모아 둔 이벤트를 한 번에 저장한다. 새로 모인 것이 없으면 아무것도 하지 않는다.

        단계마다 저장하면 저장소 왕복 시간이 단계 수만큼 검색에 더해진다. 그래서 요청이 끝날 때
        한 번만 쓴다.
        """
        pending = self.events[self.saved :]
        if self.store is None or self.storage_status == "failed" or not pending:
            return
        try:
            async with asyncio.timeout(2.0):
                await self.store.append(
                    self.request_id,
                    pending,
                    conversation_id=self.conversation_id,
                    message_id=self.message_id,
                )
            self.saved += len(pending)
        except Exception as exc:  # noqa: BLE001 - 진단 저장 장애가 검색을 깨뜨리지 않는다
            self.storage_status = "failed"
            logger.warning(
                "search_trace_write_failed request_id=%s error_type=%s",
                self.request_id,
                type(exc).__name__,
            )

    def _export_call(self, stage: str, elapsed_ms) -> None:
        """공급자 호출이면 그 시간을 평가 회차로 내보낸다.

        **어느 단계의 호출인지는 이 객체가 안다.** 공급자 어댑터는 자기가 어느 단계에서
        불렸는지 모르므로(`model_response`라는 이름만 적는다), 그 호출을 감싸고 있던 단계를
        여기서 붙인다 — `self.stage`는 마지막으로 `started`를 적은 단계이고 공급자 응답은
        `received`라 그 값을 덮지 않는다.

        실패를 삼킨다. 평가를 위해 둔 장치가 사용자의 검색을 깨뜨리면 쓸모와 대가가 맞지 않는다.
        """
        if self.call_recorder is None or stage != "model_response" or elapsed_ms is None:
            return
        try:
            self.call_recorder.observe_call(
                request_id=self.request_id,
                stage=self.stage,
                # 공급자 어댑터가 호출 안에서 재시도하지 않으므로 호출 하나가 곧 시도 하나다.
                attempt=1,
                elapsed_ms=float(elapsed_ms),
            )
        except Exception:  # noqa: BLE001 - 관측 기록 실패가 검색을 깨뜨리지 않게 한다
            logger.warning("공급자 호출 시간 기록 실패 stage=%s", self.stage, exc_info=True)

    def payload(self) -> dict:
        return {"request_id": self.request_id}


async def record(stage: str, status: str, data: dict | None = None, elapsed_ms=None):
    trace = active_trace.get()
    if trace is not None:
        await trace.record(stage, status, data, elapsed_ms)
