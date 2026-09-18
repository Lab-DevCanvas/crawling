"""
`responses_doc` 규칙(라우터 안에서 `responses=` 문서화 dict 정의 금지)용 "위반" 픽스처.

역할/범위: 실제 라우터가 아니다 — `tests/unit/test_check_router_schema_separation.py`가 검사기가
이 패턴을 잡아내는지 확인하려고 참조하는 가짜 라우터다. 앱에는 등록되지 않는다.
"""

from typing import Any

from fastapi import APIRouter

from src.api.schemas.errors import ProblemDetail

router = APIRouter(prefix="/bad", tags=["bad"])

_NOT_FOUND_RESPONSE: dict[int | str, dict[str, Any]] = {
    404: {"model": ProblemDetail, "description": "없음"}
}


@router.get("/thing", responses=_NOT_FOUND_RESPONSE)
def get_thing() -> dict:
    return {}


@router.get("/other", responses={410: {"model": ProblemDetail, "description": "사라짐"}})
def get_other() -> dict:
    return {}
