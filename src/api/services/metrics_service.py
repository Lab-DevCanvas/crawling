"""
MetricsService — `/metrics/summary` API의 비즈니스 로직 계층.

역할/범위: `MetricsRepository`(src/infra/repositories/metrics_repository.py)의 집계 결과를
API 응답 dict로 조립한다. 필드 구성의 유일 진실은 `src/api/schemas/metrics.py`다 — 지어낸 지표는
넣지 않는다.
"""

from src.core.ports.metrics_repository import MetricsRepositoryPort
from src.core.services.activity_period import today_kst


class MetricsService:
    def __init__(self, repository: MetricsRepositoryPort):
        self._repository = repository

    def get_summary(self) -> dict:
        return {
            "total_activities": self._repository.total_activities(),
            "by_category": self._repository.count_by_field("category"),
            "by_period_status": self._repository.count_by_period_status(today_kst()),
            "by_source": self._repository.count_by_field("source"),
            "refinement_coverage": self._repository.refinement_coverage(),
            "merged_duplicates": self._repository.merged_duplicates_count(),
        }
