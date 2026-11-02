"""
저장소 연결 오류를 횟수 제한으로 다시 시도한다 — 배치 경로의 앱 단 재시도.

역할/범위: 드라이버의 재시도는 두 가지다. 서버를 **고르는** 단계는 `serverSelectionTimeoutMS` 동안
기다리고(배치는 `get_batch_db()`가 30초로 둔다), `retryWrites`는 서버를 고른 **뒤** 네트워크 오류가
나면 한 번 다시 보낸다. 그 둘을 넘긴 오류만 여기에 온다.

연결 계열 오류만 다시 시도한다. 중복 키나 검증 실패는 다시 보내도 같고, 다시 보내면 원인만 늦게
드러난다. 쓰기는 전부 멱등 upsert라 같은 묶음을 다시 보내도 중복이나 버전 증가가 생기지 않는다.

**수집은 다시 돌리지 않는다.** 저장 단계만 다시 시도하므로 대상 사이트에 요청이 더 나가지 않고, 호출
한도도 다시 쓰지 않는다.
"""

import logging
import time
from collections.abc import Callable
from typing import TypeVar

from pymongo.errors import (
    AutoReconnect,
    NetworkTimeout,
    NotPrimaryError,
    ServerSelectionTimeoutError,
)

from src.shared.config import get_settings
from src.shared.secret_scrub import scrub

T = TypeVar("T")

logger = logging.getLogger(__name__)

#: 다시 시도해 나아질 수 있는 오류. 나머지는 그대로 올린다.
RETRYABLE_ERRORS = (AutoReconnect, NetworkTimeout, NotPrimaryError, ServerSelectionTimeoutError)


class StorageRetry:
    """재시도 정책 하나. 몇 번 다시 시도했는지 세어 결과로 남긴다."""

    def __init__(self) -> None:
        settings = get_settings()
        self._attempts = settings.mongodb_batch_retry_attempts
        self._backoff = settings.mongodb_batch_retry_backoff_seconds
        self.retries = 0

    def call(self, operation: Callable[[], T]) -> T:
        """`operation`을 실행한다. 연결 오류면 지수 백오프로 다시 시도하고, 시도 횟수를 다 쓰면
        마지막 오류를 그대로 올린다."""
        for attempt in range(1, self._attempts + 1):
            try:
                return operation()
            except RETRYABLE_ERRORS as e:
                if attempt == self._attempts:
                    raise
                wait = self._backoff * 2 ** (attempt - 1)
                self.retries += 1
                logger.warning(
                    "[storage] 연결 오류, %.0f초 후 재시도 (%d/%d): %s",
                    wait,
                    attempt,
                    self._attempts,
                    scrub(type(e).__name__),
                )
                time.sleep(wait)
        raise AssertionError("시도 횟수 하한이 1이라 도달하지 않는다")
