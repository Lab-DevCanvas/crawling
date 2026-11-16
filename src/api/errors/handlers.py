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
import traceback
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from src.api.errors.problem_details import problem_response
from src.api.middleware.correlation import get_correlation_id
from src.api.schemas.ai_search import AISearchStreamError
from src.core.ports.alerting import AlertLevel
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


#: 알림 본문에 넣는 스택 줄 수. 전부 넣지 않는 이유: 받는 쪽에 길이 상한이 있어 잘리고, 잘린
#: 자리가 하필 원인일 수 있다. 맨 **아래**쪽을 쓴다 — 예외가 난 자리가 거기 있다.
_STACK_LINES = 6


def _alert_about(request: Request, exc: Exception, correlation_id: str) -> None:
    """서버 오류를 사람에게 알린다 — **응답을 막지 않는다.**

    왜 여기서 보내는가: 500은 "누가 봐야 하는 일"의 정의다. 로그에만 남기면 사람이 로그를 볼
    이유가 생길 때까지 아무도 모르고, 그 이유는 보통 사용자의 제보다.

    왜 묶는가: 의존 하나가 죽으면 같은 예외가 초당 수십 번 난다. 그대로 보내면 받는 쪽이
    거절하기 시작하고 **그때 들어온 다른 종류의 알림이 함께 버려진다.** 묶는 규칙과 묶인 건수는
    `src/core/services/alert_throttle.py`가 갖는다.

    보내는 수단은 앱 상태에서 꺼낸다 — 이 계층은 그 수단이 무엇인지 모른다(`src/api/main.py`가
    조립한다). 수단이 없는 환경(시험·로컬)에서는 아무것도 하지 않는다.
    """
    alerts = getattr(request.app.state, "alerts", None)
    throttle = getattr(request.app.state, "alert_throttle", None)
    if alerts is None or throttle is None:
        return
    kind = type(exc).__name__
    decision = throttle.decide(f"{kind}:{request.url.path}", datetime.now(ZoneInfo("Asia/Seoul")))
    if not decision.should_send:
        return
    trace = traceback.format_exc().strip().splitlines()
    lines = [
        f"종류: {kind}",
        f"경로: {request.method} {request.url.path}",
        f"요청 식별자: {correlation_id}",
        f"이 창에서 발생: {decision.occurrences}건",
        "",
        *trace[-_STACK_LINES:],
    ]
    delivery = alerts.send("서버 오류", lines, AlertLevel.FAILURE)
    # 보내기 결과를 **로그에 남긴다.** 남기지 않으면 "알림이 꺼져 있었다"와 "알릴 일이
    # 없었다"를 읽는 사람이 가를 수 없다.
    logger.info("alert delivery=%s kind=%s", delivery.value, kind)


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """`AppError`가 아닌 나머지 모든 예외(진짜 500) — 스택트레이스나 예외 메시지를 클라이언트에
    노출하지 않고 고정 메시지("internal server error")로 응답한다. 실제 예외는 correlationId와
    함께 로그에 남고, **같은 식별자로 알림이 간다.**"""
    correlation_id = get_correlation_id(request)
    logger.exception(
        "unhandled error on %s %s: %s (correlationId=%s)",
        request.method,
        request.url.path,
        exc,
        correlation_id,
    )
    _alert_about(request, exc, correlation_id)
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
