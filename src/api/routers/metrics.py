"""
`/metrics` 라우터 — 서비스 지표(KPI) 측정 API.

역할/범위: `common_activities` 컬렉션 전체를 대상으로 한 스냅샷 집계(카테고리/기간상태/출처별
건수, 정제 진행률, 중복 병합 건수)를 반환하는 조회 전용 API다. 무인증 공개 API로, 이 저장소의
다른 라우터와 동일한 패턴(라우터는 HTTP 계약만, 실제 집계는 service/repository 계층에, 응답 모델
조립은 `src/api/presenters/metrics_presenter.py`에 위임)을 따른다.
"""

from fastapi import APIRouter, Depends

from src.api.deps import get_metrics_service
from src.api.presenters.metrics_presenter import to_metrics_summary_response
from src.api.schemas.metrics import MetricsSummaryResponse
from src.api.services.metrics_service import MetricsService

router = APIRouter(prefix="/metrics", tags=["metrics"])


@router.get("/summary", response_model=MetricsSummaryResponse)
def get_metrics_summary(
    service: MetricsService = Depends(get_metrics_service),
) -> MetricsSummaryResponse:
    return to_metrics_summary_response(service.get_summary())
