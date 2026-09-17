"""
DashboardService — `GET /dashboard/sources` 운영 대시보드 API의 비즈니스 로직 계층.

역할/범위: `DashboardRepository`(src/common/repositories/dashboard_repository.py)가 계산한
소스별 집계를 그대로 조회 순서만 정해 반환하는 얇은 계층이다 — 페이지네이션이 필요 없을 만큼
소스 수가 적으므로(11개 안팎, SOURCE_REGISTRY 기준) 별도 규칙 없이 전체를 한 번에 반환한다.
"""

from src.common.repositories.dashboard_repository import DashboardRepository
from src.common.source_registry import SOURCE_REGISTRY


class DashboardService:
    def __init__(self, repository: DashboardRepository):
        self._repository = repository

    def list_source_summaries(self) -> list[dict]:
        """`SOURCE_REGISTRY`에 등록된 전체 소스를 이름순으로 순회하며 각각의 운영 상태 요약을
        계산한다. 등록되지 않은(SOURCE_REGISTRY 밖) 소스는 대상이 아니다 — 이 API는 "collector가
        실제로 아는 소스"만 보여준다."""
        sources = sorted(SOURCE_REGISTRY)
        return self._repository.all_summaries(sources)
