"""
`/metrics` 응답 변환기 — `MetricsService`가 조립한 집계 dict를 HTTP 응답 모델로 바꾼다.

역할/범위: 라우터(`src/api/routers/metrics.py`)는 서비스 호출 결과를 여기 함수에 넘기기만 한다.
응답 모델 정의 자체는 `src/api/schemas/metrics.py`에 있고, 집계 계산은 `MetricsRepository`가 한다 —
이 모듈은 dict → 모델 매핑만 한다(순수 함수라 FastAPI 앱 없이 단위 테스트할 수 있다).
"""

from collections.abc import Mapping
from typing import Any

from src.api.schemas.metrics import MetricsSummaryResponse


def to_metrics_summary_response(summary: Mapping[str, Any]) -> MetricsSummaryResponse:
    """집계 dict → `MetricsSummaryResponse`. 키 이름은 `MetricsService.get_summary()`가 만드는
    그대로이고, 필드가 빠져 있으면 pydantic 검증에서 바로 드러난다(기본값을 채우지 않는다 —
    지표가 누락된 채 0으로 보이는 것보다 실패하는 쪽이 안전하다)."""
    return MetricsSummaryResponse.model_validate(dict(summary))
