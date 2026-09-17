"""
`/dashboard` 라우터 — 운영 대시보드 집계 API(REQ-F-026).

역할/범위: 이 저장소는 백엔드 전용이라(프론트엔드는 별도 프로젝트) "대시보드"는 화면이 아니라
집계 API를 뜻한다 — 프론트가 이 응답을 받아 화면을 그린다. `GET /dashboard/sources` 하나만
제공하며, 등록된 전체 소스(`src/common/source_registry.py`의 `SOURCE_REGISTRY`) 각각에 대해
운영 상태(활성화 여부, 정책 상태, raw/common 건수, 마지막 수집 시각, 마지막 크롤 작업 상태)를
한 번에 반환한다. 실제 계산은 `DashboardService`/`DashboardRepository`에 위임하고, 이 파일은
HTTP 계약만 정의한다(docs/layer-responsibilities.md 참고).

`/crawl-jobs`, `/source-configs`와 동일하게 이 API도 무인증 공개 API다(데모/내부용, 인증은
추후 별도 처리 예정) — 조회 전용(GET)이라 부작용도 없다.
"""

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from src.api.deps import get_dashboard_service
from src.api.services.dashboard_service import DashboardService

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


class SourceDashboardSummary(BaseModel):
    source: str = Field(..., description="소스명(SOURCE_REGISTRY 키, 예: 'linkareer')")
    enabled: bool = Field(
        ..., description="SourceConfigRepository.is_enabled() 결과 — source_configs에 레코드가 없으면 true(기존 원칙)"
    )
    policy_status: str | None = Field(
        default=None, description="SourceConfig가 있으면 그 policy_status, 없으면 null"
    )
    raw_count: int = Field(..., description="raw_<source> 컬렉션 문서 수")
    common_count: int = Field(..., description="common_activities에서 source가 이 소스인 문서 수(병합된 복제본 포함)")
    last_collected_at: datetime | None = Field(
        default=None, description="raw_<source>에서 last_seen_at 최댓값 — 문서가 없으면 null"
    )
    last_crawl_job_status: str | None = Field(
        default=None,
        description="이 소스가 포함된(source가 이 소스명이거나 'all') 가장 최근 crawl job의 상태 — 없으면 null",
    )


class DashboardSourcesResponse(BaseModel):
    sources: list[SourceDashboardSummary]


@router.get("/sources", response_model=DashboardSourcesResponse)
def get_dashboard_sources(
    service: DashboardService = Depends(get_dashboard_service),
) -> DashboardSourcesResponse:
    """등록된 전체 소스의 운영 상태 요약을 한 번에 반환한다(REQ-F-026 "소스별 상태를 한눈에 보는
    운영 대시보드")."""
    summaries = service.list_source_summaries()
    return DashboardSourcesResponse(sources=summaries)  # type: ignore[arg-type]
