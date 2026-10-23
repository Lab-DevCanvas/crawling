"""
FastAPI 예외 핸들러 — `src/api/main.py`가 앱에 등록하는 함수들.

역할/범위: 예외를 받아 로그를 남기고 `problem_details.problem_response()`로 응답을 만드는 일만
한다. 상태코드·에러코드·메시지는 예외 자신(`src/shared/errors/`)이 이미 들고 있으므로 여기서
다시 판단하지 않는다.

`AppError` 하나에만 등록하면 Starlette가 예외 타입의 MRO를 따라 가장 구체적으로 일치하는 핸들러를
찾으므로 서브클래스를 일일이 등록할 필요가 없다. `RequestValidationError`는 `AppError`를 상속하지
않는 별개 타입이라 따로 등록한다.
"""

import logging

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from src.api.errors.problem_details import problem_response
from src.api.middleware.correlation import get_correlation_id
from src.api.schemas.ai_search import AISearchStreamError
from src.shared.errors.base import AppError

logger = logging.getLogger("taco_infocroll.api")


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    """`AppError`와 그 모든 서브클래스를 Problem Details 응답으로 변환한다 — 라우터가 도메인 예외를
    `try/except`로 일일이 잡아 변환하지 않게 하는 단일 지점이다."""
    correlation_id = get_correlation_id(request)
    logger.warning(
        "app error on %s %s: [%s] %s (correlationId=%s)",
        request.method,
        request.url.path,
        exc.code,
        exc.detail,
        correlation_id,
    )
    return problem_response(
        request=request,
        status_code=exc.http_status,
        code=exc.code,
        detail=exc.detail,
        correlation_id=correlation_id,
        details=exc.details,
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """`AppError`가 아닌 나머지 모든 예외(진짜 500) — 스택트레이스나 예외 메시지를 클라이언트에
    노출하지 않고 고정 메시지("internal server error")로 응답한다. 실제 예외는 correlationId와
    함께 로그에만 남는다."""
    correlation_id = get_correlation_id(request)
    logger.exception(
        "unhandled error on %s %s: %s (correlationId=%s)",
        request.method,
        request.url.path,
        exc,
        correlation_id,
    )
    return problem_response(
        request=request,
        status_code=500,
        code="INTERNAL_ERROR",
        detail="internal server error",
        correlation_id=correlation_id,
    )


async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI 자체 요청 검증 실패(pydantic — 예: 바디/쿼리 파라미터 타입 불일치)를 나머지 에러
    경로와 같은 Problem Details 모양으로 변환한다.

    FastAPI가 만든 구조화된 에러 목록(각 항목의 `loc`/`msg`/`type`)은 버리지 않고 `details.errors`로
    옮겨 담아 클라이언트가 필드별 원인을 볼 수 있게 한다. `code`는 도메인 400 `ValidationError`가
    쓰는 `VALIDATION_FAILED`가 아니라 `REQUEST_VALIDATION_FAILED`를 쓴다 — 같은 `code`가 400과 422
    두 상태코드에서 나오면 머신 소비자가 `code`만으로 둘을 구분할 수 없기 때문이다."""
    correlation_id = get_correlation_id(request)
    errors = jsonable_encoder(exc.errors())
    summary = (
        "; ".join(
            f"{'.'.join(str(part) for part in e.get('loc', ()))}: {e.get('msg', '')}"
            for e in errors
        )
        or "request validation failed"
    )
    logger.warning(
        "request validation error on %s %s: %s (correlationId=%s)",
        request.method,
        request.url.path,
        summary,
        correlation_id,
    )
    return problem_response(
        request=request,
        status_code=422,
        code="REQUEST_VALIDATION_FAILED",
        detail=f"request validation failed: {summary}",
        correlation_id=correlation_id,
        details={"errors": errors},
    )


def search_stream_error(exc: Exception) -> AISearchStreamError:
    """이미 시작된 스트림의 오류. 내부 예외 내용은 전송하지 않는다."""
    if isinstance(exc, AppError):
        return AISearchStreamError(code=exc.code, detail=exc.detail, status=exc.http_status)
    logger.error("ai_search_stream_failed error_type=%s", type(exc).__name__)
    return AISearchStreamError(
        code="INTERNAL_ERROR", detail="검색 중 오류가 발생했습니다.", status=500
    )
