"""
DashboardRepositoryPort — `DashboardService`가 실제로 호출하는 `DashboardRepository` 메서드의
추상 인터페이스. `src/core/ports/activity_repository.py`와 동일한 목적/설계 근거
(`docs/architecture.md` 참고).
"""

from typing import Protocol


class DashboardRepositoryPort(Protocol):
    def all_summaries(self, sources: list[str]) -> list[dict]: ...
