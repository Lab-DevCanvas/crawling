"""
`response_construction` 규칙(라우터 핸들러 본문에서 응답 모델 직접 생성 금지)용 "위반" 픽스처.

역할/범위: 실제 라우터가 아니다 — `tests/unit/test_check_router_schema_separation.py`가 검사기가
이 패턴을 잡아내는지 확인하려고 참조하는 가짜 라우터다. 앱에는 등록되지 않는다.
"""

from fastapi import APIRouter

from src.api.schemas.metrics import MetricsSummaryResponse

router = APIRouter(prefix="/bad", tags=["bad"])


def _helper(payload: dict) -> MetricsSummaryResponse:
    """핸들러가 아닌 헬퍼에서의 생성은 이 규칙의 대상이 아니다(오탐 방지 확인용)."""
    return MetricsSummaryResponse(**payload)


@router.get("/summary", response_model=MetricsSummaryResponse)
def get_summary() -> MetricsSummaryResponse:
    return MetricsSummaryResponse(total=0)
