"""
CrawlJobRepositoryPort — `CrawlJobService`가 실제로 호출하는 `CrawlJobRepository` 메서드의
추상 인터페이스. `src/core/ports/activity_repository.py`와 동일한 목적/설계 근거
(`docs/architecture.md` 참고).
"""

from typing import Protocol


class CrawlJobRepositoryPort(Protocol):
    def find_active_by_source(self, source: str) -> dict | None: ...

    def create(self, target: str) -> str: ...

    def find_by_id(self, job_id: str) -> dict | None: ...

    def mark_running(self, job_id: str) -> None: ...

    def mark_completed(self, job_id: str, result: dict) -> None: ...

    def mark_failed(self, job_id: str, error: str) -> None: ...
