"""
전역 예외 핸들러 — 처리되지 않은 예외가 스택트레이스 그대로 응답에 노출되지 않게 한다.

역할/범위: FastAPI 앱(main.py)에 등록하는 핸들러 함수만 여기 둔다. 각 라우터는 도메인 예외
(ActivityNotFoundError 등)를 그대로 올려도 되고, 여기서 공통 포맷으로 변환한다 — 라우터마다
try/except를 반복하지 않기 위함.
"""

import logging

from fastapi import Request
from fastapi.responses import JSONResponse

logger = logging.getLogger("taco_infocroll.api")


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled error on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "internal server error"},
    )
