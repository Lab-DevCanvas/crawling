"""
CollectionFailureRepositoryPort — 운영 API가 수집 실패 기록을 읽는 추상 인터페이스.
`src/core/ports/activity_repository.py`와 동일한 목적/설계 근거(`docs/architecture.md` 참고).
"""

from typing import Protocol


class CollectionFailureRepositoryPort(Protocol):
    def find_recent(self, *, source: str | None, limit: int) -> list[dict]: ...
