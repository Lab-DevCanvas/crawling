"""MongoDB 명령을 요청이 지나온 길(`src/shared/observability/trail.py`)에 남긴다.

명령 이름·모음 이름·걸린 시간만 적는다. 조건과 문서는 적지 않는다 — 검색어와 프로필이 들어 있다.
드라이버는 명령을 부른 그 스레드에서 이 함수들을 부르므로, 걸음은 부른 요청의 길에 들어간다.
"""

from __future__ import annotations

import time
from typing import Final

from pymongo import monitoring

from src.shared.observability import trail

#: 요청의 일이 아니라 드라이버의 살림인 명령.
_HOUSEKEEPING: Final = frozenset({"hello", "ismaster", "ping", "endSessions", "saslStart"})

#: 끝났다는 소식이 오지 않은 명령을 들고 있는 상한. 소식이 빠져도 메모리가 늘지 않게 한다.
_OPEN_LIMIT: Final = 1000


class CommandTrail(monitoring.CommandListener):
    """시작에서 모음 이름을 적어 두고, 끝에서 걸음 하나로 남긴다."""

    def __init__(self) -> None:
        self._open: dict[int, str] = {}

    def started(self, event: monitoring.CommandStartedEvent) -> None:
        if event.command_name in _HOUSEKEEPING:
            return
        if len(self._open) >= _OPEN_LIMIT:
            self._open.clear()
        target = event.command.get(event.command_name)
        if not isinstance(target, str):
            # 이어 읽기(`getMore`)는 첫 값이 번호이고 모음 이름은 다른 칸에 있다.
            target = event.command.get("collection", "")
        self._open[event.request_id] = f"{event.command_name} {target}".strip()

    def succeeded(self, event: monitoring.CommandSucceededEvent) -> None:
        self._finish(event.request_id, event.duration_micros, "info")

    def failed(self, event: monitoring.CommandFailedEvent) -> None:
        self._finish(event.request_id, event.duration_micros, "error")

    def _finish(self, request_id: int, duration_micros: int, level: str) -> None:
        name = self._open.pop(request_id, "")
        if name:
            started = time.time() - duration_micros / 1_000_000
            trail.add(
                trail.Step("db", name, started, duration_micros / 1000, level, {"store": "mongodb"})
            )
