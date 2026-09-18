"""
운영 대시보드 집계 API(`/dashboard`) Pydantic 스키마.

역할/범위: `GET /dashboard/sources` 응답 계약만 정의한다. 실제 계산은
`DashboardService`/`DashboardRepository`가 담당한다(docs/layer-responsibilities.md 참고).
"""

from datetime import datetime

from pydantic import BaseModel, Field


class SourceDashboardSummary(BaseModel):
    source: str = Field(..., description="소스명(SOURCE_REGISTRY 키, 예: 'linkareer')")
    enabled: bool = Field(
        ...,
        description="SourceConfigRepository.is_enabled() 결과 — source_configs에 레코드가 없으면 true(기존 원칙)",
    )
    policy_status: str | None = Field(
        default=None, description="SourceConfig가 있으면 그 policy_status, 없으면 null"
    )
    raw_count: int = Field(..., description="raw_<source> 컬렉션 문서 수")
    common_count: int = Field(
        ..., description="common_activities에서 source가 이 소스인 문서 수(병합된 복제본 포함)"
    )
    last_collected_at: datetime | None = Field(
        default=None, description="raw_<source>에서 last_seen_at 최댓값 — 문서가 없으면 null"
    )
    last_crawl_job_status: str | None = Field(
        default=None,
        description="이 소스가 포함된(source가 이 소스명이거나 'all') 가장 최근 crawl job의 상태 — 없으면 null",
    )


class DashboardSourcesResponse(BaseModel):
    sources: list[SourceDashboardSummary]
