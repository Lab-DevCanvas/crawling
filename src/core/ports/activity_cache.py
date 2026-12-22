"""공개 목록과 분류 집계만 공유하는 읽기 캐시 계약."""

from collections.abc import Callable
from typing import Protocol


class ActivityCachePort(Protocol):
    def read(self, key: str, ttl: int, load: Callable[[], dict]) -> dict: ...
