"""
라우터를 폴더로 묶고 `__init__.py`에 둔 "위반" 픽스처.

역할/범위: 실제 라우터가 아니다 — `tests/unit/test_check_router_schema_separation.py`가 검사기가
**패키지 초기화 파일 안의 위반도 잡는지** 확인하려고 참조한다. 앱에는 등록되지 않는다.

예전에는 검사기가 파일 이름만 보고 `__init__.py`를 통째로 건너뛰어, 이 구성에서 규칙 다섯 개가
전부 꺼졌다. `routers/<도메인>/__init__.py`에 라우터를 두는 것은 흔한 구성이다.
"""

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/bad", tags=["bad"])


@router.get("/boom")
async def boom() -> dict:
    raise HTTPException(status_code=404, detail="없음")
