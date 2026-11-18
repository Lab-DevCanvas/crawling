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


def _alert_about(request: Request, exc: Exception, correlation_id: str) -> None:
    """서버 오류를 사람에게 알린다 — **응답을 막지 않는다.**

    왜 여기서 보내는가: 500은 "누가 봐야 하는 일"의 정의다. 로그에만 남기면 사람이 로그를 볼
    이유가 생길 때까지 아무도 모르고, 그 이유는 보통 사용자의 제보다.

    ## 왜 묶지 않는가

    전에는 같은 종류·같은 경로를 창으로 묶어 한 번만 보냈다. 묶으면 의존 하나가 죽어 같은 예외가
    초당 수십 번 날 때 채널이 조용히 유지된다 — 그 대신 **창 안에서 처음 것과 다른 고장은
    사라진다.** 이 저장소는 사건을 하나도 놓지 않는 쪽을 택했다(그 결정은 사람이 내렸다).

    그 선택의 대가는 보내는 쪽이 받는다: 받는 쪽이 속도 제한으로 거절하면 기다렸다가 다시
    보낸다(`scripts/orchestration/notifications.py`의 `RETRY_LIMIT`). 묶기는 보내는 쪽의 판단이고
    다시 보내기는 받는 쪽의 요구라, 사건이 사라지지 않는다.

    ## 왜 역추적을 여기서 자르지 않는가

    전에는 역추적의 **마지막 여섯 줄**만 보냈다. 그 여섯 줄은 "어디서 터졌는가"만 말하고 **어디서
    시작해 어떻게 거기 닿았는가**를 말하지 않는다 — 원인은 보통 경로에 있다. 지금은 예외 객체를
    그대로 넘기고, 요약(종류·사슬·터진 자리·부른 경로)과 전문(손대지 않은 역추적)을 가르는 일은
    보내는 쪽 한 곳이 한다.

    보내는 수단은 앱 상태에서 꺼낸다 — 이 계층은 그 수단이 무엇인지 모른다(`src/api/main.py`가
    조립한다). 수단이 없는 환경(시험·로컬)에서는 아무것도 하지 않는다.
    """
    alerts = getattr(request.app.state, "alerts", None)
    if alerts is None:
        return
    delivery = alerts.send_exception(
        "서버 오류",
        exc,
        AlertLevel.FAILURE,
        context=(
            f"경로: {request.method} {request.url.path}",
            f"요청 식별자: {correlation_id}",
        ),
        trace_id=correlation_id,
    )
    # 보내기 결과를 **로그에 남긴다.** 남기지 않으면 "알림이 꺼져 있었다"와 "알릴 일이
    # 없었다"를 읽는 사람이 가를 수 없다.
    logger.info(
        "alert delivery=%s kind=%s correlationId=%s",
        delivery.value,
        type(exc).__name__,
        correlation_id,
    )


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
