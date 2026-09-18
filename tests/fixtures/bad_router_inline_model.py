"""
`scripts/check_router_schema_separation.py` 테스트용 "위반" 픽스처.

역할/범위: 이 파일 자체는 실제 라우터가 아니다 — `test_check_router_schema_separation.py`가
"라우터 파일 안에 pydantic 모델이 인라인으로 정의돼 있으면 검사 스크립트가 잡아내는지"를
검증하기 위해 참조하는 가짜 라우터다. 실제 앱에는 등록되지 않는다.
"""

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/bad", tags=["bad"])


class InlineDefinedResponse(BaseModel):
    value: int


@router.get("/thing", response_model=InlineDefinedResponse)
def get_thing() -> InlineDefinedResponse:
    return InlineDefinedResponse(value=1)
