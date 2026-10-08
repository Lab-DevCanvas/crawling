"""
`response_construction` 규칙의 **우회 형태**용 "위반" 픽스처.

역할/범위: 실제 라우터가 아니다 — `tests/unit/test_check_router_schema_separation.py`가 검사기가
이 형태들까지 잡아내는지 확인하려고 참조하는 가짜 라우터다. 앱에는 등록되지 않는다.

여기 담은 두 형태는 **예전에 검사기를 빠져나갔다.** 호출 대상의 마지막 식별자만 보던 탓이다 —
점 표기는 모듈 이름 뒤의 타입을 못 보고, 생성 메서드는 마지막 식별자가 메서드 이름이라
응답 모델 접미사와 맞지 않았다. 둘 다 리팩터 중에 자연히 나오는 모양이다.
"""

from fastapi import APIRouter

from src.api.schemas import metrics

router = APIRouter(prefix="/bad", tags=["bad"])


@router.get("/dotted", response_model=metrics.MetricsSummaryResponse, responses={})
async def dotted() -> metrics.MetricsSummaryResponse:
    # 점 표기로 생성 — 마지막 식별자가 타입 이름이지만 `ast.Name`이 아니다.
    return metrics.MetricsSummaryResponse(
        total=0, by_source={}, by_category={}, by_period_status={}, last_collected_at=None
    )


@router.get("/validated", response_model=metrics.MetricsSummaryResponse, responses={})
async def validated() -> metrics.MetricsSummaryResponse:
    # 생성 메서드로 우회 — 마지막 식별자가 `model_validate`다.
    return metrics.MetricsSummaryResponse.model_validate(
        {
            "total": 0,
            "by_source": {},
            "by_category": {},
            "by_period_status": {},
            "last_collected_at": None,
        }
    )
