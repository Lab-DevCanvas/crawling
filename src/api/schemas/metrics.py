"""
서비스 지표(KPI) 측정 API(REQ-F-029, `/metrics`) Pydantic 스키마.

역할/범위: `GET /metrics/summary` 응답 계약만 정의한다. 필드 구성은
`MetricsService.get_summary()`(src/api/services/metrics_service.py)가 실제로 조립하는 dict와
`MetricsRepository`(src/common/repositories/metrics_repository.py)의 반환 타입을 그대로 따른다 —
지어낸 지표는 넣지 않는다. `docs/metrics.md`에 응답 예시와 각 필드의 의미가 설명돼 있다.
"""

from pydantic import BaseModel, Field


class MetricsSummaryResponse(BaseModel):
    total_activities: int = Field(..., description="common_activities 컬렉션 전체 문서 수")
    by_category: dict[str, int] = Field(
        ..., description="category 값별 문서 수(null/누락 문서는 제외) — 예: {'contest': 400, 'youth-policy': 300}"
    )
    by_period_status: dict[str, int] = Field(
        ..., description="period_status 값별 문서 수(null/누락 문서는 제외) — 예: {'ongoing': 900, 'expired': 50}"
    )
    by_source: dict[str, int] = Field(
        ..., description="source 값별 문서 수(null/누락 문서는 제외) — 예: {'linkareer': 200, 'bokjiro': 100}"
    )
    refinement_coverage: dict[str, int] = Field(
        ...,
        description=(
            "REQ-F-008~013(2단계 데이터 정제) 진행률 — {'refined': N, 'not_yet_refined': N} 형태로, "
            "refinement_confidence가 채워졌는지 기준으로 나눈다"
        ),
    )
    merged_duplicates: int = Field(
        ..., description="REQ-F-012(교차 출처 자동 병합)로 다른 문서에 흡수된(merged_into가 채워진) 문서 수"
    )
