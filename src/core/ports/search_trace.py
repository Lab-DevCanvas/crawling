"""요청별 검색 실행 기록 저장 계약. 평가용 후보 관측과 독립적인 제품 진단 기록이다."""

from typing import Protocol

from src.core.types.ai_search import SearchTraceEvent


class SearchTracePort(Protocol):
    async def append(
        self,
        request_id: str,
        event: SearchTraceEvent,
        *,
        conversation_id: str | None,
        message_id: str | None,
    ) -> None: ...
