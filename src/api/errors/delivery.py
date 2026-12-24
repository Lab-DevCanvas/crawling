"""오류를 알리는 일을 **응답 뒤로** 미룬다.

알림은 바깥 서비스를 기다린다. 응답이 그것을 기다리면 받는 쪽이 느린 날 오류 응답이 몇 초씩 늦고,
같은 스레드를 나눠 쓰는 멀쩡한 요청까지 밀린다. 그래서 줄에 세우고 스레드 하나가 차례로 보낸다.

줄이 가득 차면 그 건은 버리고 로그에 남긴다. 끝없이 쌓으면 고장이 길어지는 날 메모리가 먼저 떨어진다.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from typing import Final

logger = logging.getLogger("taco_infocroll.observability")

#: 기다리는 건수의 상한.
QUEUE_LIMIT: Final = 200
#: 끝낼 때 남은 것을 보내며 기다리는 상한(초).
CLOSE_TIMEOUT_SECONDS: Final = 5.0


class ReportQueue:
    """스레드 하나가 차례로 보내는 줄."""

    def __init__(self, *, limit: int = QUEUE_LIMIT) -> None:
        self._waiting: queue.Queue[Callable[[], None] | None] = queue.Queue(maxsize=limit)
        self._worker = threading.Thread(target=self._run, name="error-reports", daemon=True)
        self._worker.start()

    def submit(self, report: Callable[[], None]) -> bool:
        """줄에 세운다. 기다리지 않는다. 가득 차서 버렸으면 거짓이다."""
        try:
            self._waiting.put_nowait(report)
        except queue.Full:
            logger.error("오류 보고를 버렸다(대기열이 가득 찼다)")
            return False
        return True

    def close(self) -> None:
        """남은 것을 정해진 시간 안에서만 보내고 끝낸다."""
        until = time.monotonic() + CLOSE_TIMEOUT_SECONDS
        try:
            self._waiting.put(None, timeout=CLOSE_TIMEOUT_SECONDS)
        except queue.Full:
            pass
        self._worker.join(max(0.0, until - time.monotonic()))
        if self._worker.is_alive():
            logger.warning("오류 보고를 다 보내지 못하고 끝낸다: %d건", self._waiting.qsize())

    def _run(self) -> None:
        while (report := self._waiting.get()) is not None:
            try:
                report()
            except Exception as error:  # noqa: BLE001 - 한 건이 터져도 다음 건은 보내야 한다
                logger.error("오류 보고가 실패했다: %s", type(error).__name__)
