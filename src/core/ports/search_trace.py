"""요청별 검색 실행 기록 저장 계약. 평가용 후보 관측과 독립적인 제품 진단 기록이다."""

from collections.abc import Sequence
from typing import Protocol

from src.core.types.ai_search import SearchTraceEvent


class SearchTracePort(Protocol):
    async def append(
        self,
        request_id: str,
        events: Sequence[SearchTraceEvent],
        *,
        conversation_id: str | None,
        message_id: str | None,
    ) -> None:
        """이벤트 여럿을 한 번에 담는다. 이미 담긴 순번은 덮어쓰지 않는다."""
        ...
