"""
`/dashboard` 응답 변환기 — `DashboardService`가 계산한 소스별 집계(dict)를 HTTP 응답 모델로 바꾼다.

역할/범위: 라우터(`src/api/routers/dashboard.py`)는 서비스 호출 결과를 여기 함수에 넘기기만 하고,
요약 항목 모델 변환과 목록 래퍼 조립은 이 모듈이 맡는다. 응답 모델 정의 자체는
`src/api/schemas/dashboard.py`에 있고, 집계 계산은 `DashboardRepository`가 한다 — 이 모듈은 dict →
모델 매핑만 한다(순수 함수라 FastAPI 앱 없이 단위 테스트할 수 있다).
"""

from collections.abc import Iterable, Mapping
from typing import Any

from src.api.schemas.dashboard import DashboardSourcesResponse, SourceDashboardSummary


def to_source_dashboard_summary(summary: Mapping[str, Any]) -> SourceDashboardSummary:
    """집계 dict → `SourceDashboardSummary`. 키 이름은 `DashboardRepository.source_summary()`가
    만드는 그대로이며, 값이 없는 필드(`policy_status`/`last_collected_at`/`last_crawl_job_status`)는
    `None`으로 온다."""
    return SourceDashboardSummary.model_validate(dict(summary))


def to_dashboard_sources_response(
    summaries: Iterable[Mapping[str, Any]],
) -> DashboardSourcesResponse:
    """`GET /dashboard/sources` 응답. 소스 수가 적어 페이지네이션 없이 전체를 담으며, 순서는
    서비스가 정한 순서(소스명 오름차순)를 그대로 유지한다."""
    return DashboardSourcesResponse(sources=[to_source_dashboard_summary(s) for s in summaries])
