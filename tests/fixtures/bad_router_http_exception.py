"""
`http_exception` 규칙(라우터 안에서 `raise HTTPException` 금지)용 "위반" 픽스처.

역할/범위: 실제 라우터가 아니다 — `tests/unit/test_check_router_schema_separation.py`가 검사기가
이 패턴을 잡아내는지 확인하려고 참조하는 가짜 라우터다. 앱에는 등록되지 않는다.
"""

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/bad", tags=["bad"])


@router.get("/thing")
def get_thing() -> dict:
    raise HTTPException(status_code=404, detail="없음")
