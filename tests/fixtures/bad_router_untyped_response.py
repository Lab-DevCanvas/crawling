"""
`typed_response` 규칙(반환 애너테이션 없음 / 타입 없는 dict 반환 / `response_model=` 누락 금지)용
"위반" 픽스처.

역할/범위: 실제 라우터가 아니다 — `tests/unit/test_check_router_schema_separation.py`가 검사기가
이 패턴들을 잡아내는지 확인하려고 참조하는 가짜 라우터다. 앱에는 등록되지 않는다. 세 가지 위반
형태를 하나씩 담고 있다.
"""

from typing import Any

from fastapi import APIRouter

from src.api.schemas.raw import RawListResponse

router = APIRouter(prefix="/bad", tags=["bad"])


@router.get("/untyped-dict")
def get_untyped_dict() -> dict:
    """위반 1 — 타입 없는 dict 반환."""
    return {}


@router.get("/untyped-dict-subscript")
def get_untyped_dict_subscript() -> dict[str, Any]:
    """위반 2 — 첨자를 붙여도 타입 없는 dict는 마찬가지다."""
    return {}


@router.get("/no-annotation")
def get_without_annotation():
    """위반 3 — 반환 애너테이션 자체가 없다."""
    return {}


@router.get("/missing-response-model")
def get_missing_response_model() -> RawListResponse:
    """위반 4 — 반환 타입은 named 모델인데 데코레이터에 `response_model=`이 없다."""
    return RawListResponse(total=0, items=[])
