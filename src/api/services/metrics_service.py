"""
MetricsService — `/metrics/summary` API의 비즈니스 로직 계층.

역할/범위: `MetricsRepository`(src/common/repositories/metrics_repository.py)의 집계 결과를
API 응답 dict로 조립한다. 필드 구성 자체는 REQ-F-029 작업 지시의 기준선 그대로다 — 지어낸 지표는
넣지 않는다.
"""

from src.common.repositories.metrics_repository import MetricsRepository


class MetricsService:
    def __init__(self, repository: MetricsRepository):
        self._repository = repository

    def get_summary(self) -> dict:
        return {
            "total_activities": self._repository.total_activities(),
            "by_category": self._repository.count_by_field("category"),
            "by_period_status": self._repository.count_by_field("period_status"),
            "by_source": self._repository.count_by_field("source"),
            "refinement_coverage": self._repository.refinement_coverage(),
            "merged_duplicates": self._repository.merged_duplicates_count(),
        }
