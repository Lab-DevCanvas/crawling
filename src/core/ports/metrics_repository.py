"""
MetricsRepositoryPort — `MetricsService`가 실제로 호출하는 `MetricsRepository` 메서드의 추상
인터페이스. `src/core/ports/activity_repository.py`와 동일한 목적/설계 근거
(`docs/architecture.md` 참고).
"""

from datetime import date
from typing import Protocol


class MetricsRepositoryPort(Protocol):
    def total_activities(self) -> int: ...

    def count_by_field(self, field: str) -> dict[str, int]: ...

    def count_by_period_status(self, today: date) -> dict[str, int]: ...

    def refinement_coverage(self) -> dict[str, int]: ...

    def merged_duplicates_count(self) -> int: ...
