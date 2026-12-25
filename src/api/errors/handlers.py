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
from collections.abc import Callable
from datetime import UTC, datetime

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from src.api.errors.problem_details import problem_response
from src.api.middleware.correlation import get_correlation_id
from src.api.schemas.ai_search import AISearchStreamError
from src.core.ports.alerting import AlertLevel
from src.core.ports.error_tracking import TrackedError
from src.shared.errors.base import AppError
from src.shared.errors.digest import DailyDigest, digest_lines
from src.shared.errors.storage import (
    RETRY_AFTER_SECONDS,
    StorageUnavailableError,
    connection_was_lost,
)

logger = logging.getLogger("taco_infocroll.api")

#: 이 코드부터는 우리 쪽의 고장이다.
SERVER_ERROR = 500


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    """`AppError`와 그 모든 서브클래스를 Problem Details 응답으로 변환한다 — 라우터가 도메인 예외를
    `try/except`로 일일이 잡아 변환하지 않게 하는 단일 지점이다.

    5xx로 답하는 것은 이름이 있어도 **우리 쪽의 고장**이다. 예상하지 못한 오류와 똑같이 추적에 남기고
    알린다. 저장소 끊김만 예외다 — 하루 요약이 센다(`unhandled_exception_handler`의 사유)."""
    correlation_id = get_correlation_id(request)
    logger.warning(
        "app error on %s %s: [%s] %s (correlationId=%s)",
        request.method,
        request.url.path,
        exc.code,
        exc.detail,
        correlation_id,
    )
    if exc.http_status >= SERVER_ERROR and not isinstance(exc, StorageUnavailableError):
        _report(request, exc, correlation_id)
    return problem_response(
        request=request,
        status_code=exc.http_status,
        code=exc.code,
        detail=exc.detail,
        correlation_id=correlation_id,
        details=exc.details,
    )


def track_error(request: Request, exc: Exception) -> TrackedError | None:
    """서버의 오류를 추적 서비스에 남긴다 — **남기는 함수는 이것 하나다.**

    아래 중앙 핸들러와, 그 핸들러에 닿지 않는 오류를 넘기는 검색 경로가 부른다. 검색은 응답이 이미
    시작됐거나(`src/api/streams/ai_search.py`) 답을 내면서 삼킨 거절을 넘긴다. 한 오류는 한 곳만 지난다.

    4xx로 답하는 `AppError`와 커넥션 끊김은 남기지 않는다. 앞의 것은 우리가 정한 응답이고, 뒤의 것은
    손쓸 일이 아니라 하루 요약이 센다.
    """
    errors = getattr(request.app.state, "errors", None)
    if errors is None or connection_was_lost(exc) or isinstance(exc, StorageUnavailableError):
        return None
    named = exc if isinstance(exc, AppError) else None
    if named is not None and named.http_status < SERVER_ERROR:
        return None
    links = _visitor_links(request)
    return errors.capture(
        exc,
        trace_id=get_correlation_id(request),
        # 실제 경로가 아니라 **틀**을 적는다. 실제 경로에는 식별자가 들어 있다.
        tags={
            "method": request.method,
            "route": str(getattr(request.scope.get("route"), "path", "unmatched")),
            "status": str(named.http_status if named else SERVER_ERROR),
            "machine": str(getattr(request.app.state, "machine_role", "") or "unknown"),
            **({"error_code": named.code} if named else {}),
            # 누구의 요청인가 — 제품 분석이 이미 정한 무작위 식별자만 싣는다.
            **(
                {"visitor": visitor}
                if (visitor := str(getattr(request.state, "visitor_id", "") or ""))
                else {}
            ),
        },
        trail=tuple(getattr(request.state, "trail", ())),
        details={
            **({"error": {"code": named.code, "details": named.details}} if named else {}),
            **({"posthog": links} if links else {}),
        },
    )


def _visitor_links(request: Request) -> dict[str, str]:
    """이 오류를 겪은 방문자의 행동을 여는 주소. 분석이 꺼졌거나 누구인지 모르면 비어 있다."""
    return dict(getattr(request.state, "visitor_links", None) or {})


def _tracked_line(tracked: TrackedError | None) -> tuple[str, ...]:
    """알림에 더할 줄. 추적이 꺼져 있으면 줄을 더하지 않는다."""
    if tracked is None:
        return ()
    if tracked.url:
        return (f"Sentry: {tracked.url}",)
    return (f"Sentry 사건: {tracked.event_id} (SENTRY_ORG_SLUG가 비어 링크가 없다)",)


def _alert_about(
    request: Request,
    exc: Exception,
    correlation_id: str,
    *,
    tracked: TrackedError | None = None,
    title: str = "서버 오류",
    level: AlertLevel = AlertLevel.FAILURE,
) -> None:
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
        title,
        exc,
        level,
        context=(
            f"경로: {request.method} {request.url.path}",
            f"요청 식별자: {correlation_id}",
            *_tracked_line(tracked),
            *(f"{name}: {url}" for name, url in _visitor_links(request).items()),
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


#: 등급 낮춘 사건을 하루 단위로 세는 자리.
#:
#: 프로세스 안에 둔다 — 이 기계는 사고 이력이 사는 파일에 쓸 수 없다. 그 대가와 이유는
#: `src/shared/errors/digest.py`가 적는다.
_DIGEST = DailyDigest()


def _count_for_the_daily_digest(request: Request, exc: Exception, correlation_id: str) -> None:
    """사건을 세고, 날이 바뀌었으면 지난 날의 요약을 보낸다.

    개별 사건을 보내지 않는 이유는 위 주석에 있다. 보내는 것은 **센 것**이다.
    """
    logger.info(
        "storage connection lost kind=%s correlationId=%s",
        type(exc).__name__,
        correlation_id,
    )
    finished = _DIGEST.add(type(exc).__name__, now=datetime.now(UTC))
    if finished is None:
        return
    alerts = getattr(request.app.state, "alerts", None)
    if alerts is None:
        return
    day, counted, kinds = finished
    _later(
        request,
        lambda: alerts.send(
            "저장소 연결 끊김 — 하루 요약",
            digest_lines(day, counted, kinds),
            AlertLevel.WARNING,
            trace_id=correlation_id,
        ),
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
    if connection_was_lost(exc):
        # **500이 아니다.** 500은 "우리 코드가 틀렸다"는 뜻이고 부르는 쪽은 다시 해도
        # 소용없다고 읽는다. 커넥션이 죽은 것은 그 반대다 — 다시 하면 된다.
        #
        # 알림도 FAILURE가 아니다. 2026-12-10 오후에 이것이 FAILURE로 왔고, 사람은
        # `database removed`를 "DB가 사라졌다"로 읽었다. DB는 살아 있었다. 손쓸 일이
        # 없는 고장을 손쓰라고 부르면 **정작 손쓸 일이 왔을 때 믿지 않게 된다.**
        #
        # 조용히 삼키지도 않는다: 같은 것이 계속 오면 풀러나 서버가 정말 아픈 것이고,
        # 그 판단은 횟수를 보는 사람이 한다. 그래서 **하루에 한 번** 센 것을 보낸다 —
        # 등급이 낮아도 올 때마다 오면 채널은 똑같이 시끄럽고, 풀러가 설정을 다시 읽는
        # 순간에는 여러 요청이 동시에 끊겨 한 사건이 알림 여러 개가 된다.
        _count_for_the_daily_digest(request, exc, correlation_id)
        response = problem_response(
            request=request,
            status_code=StorageUnavailableError.http_status,
            code=StorageUnavailableError.code,
            detail="storage temporarily unavailable",
            correlation_id=correlation_id,
        )
        response.headers["Retry-After"] = str(RETRY_AFTER_SECONDS)
        return response

    _report(request, exc, correlation_id)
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


def _report(request: Request, exc: Exception, correlation_id: str) -> None:
    """남기고 알린다. **추적이 먼저다** — 사건 식별자가 있어야 알림이 그 사건을 가리킬 수 있다.

    남기는 것은 바로 한다. 추적 도구가 자기 스레드로 보내므로 기다리지 않고, 알림이 밀려도 사건은
    빠지지 않는다. 알림은 바깥 서비스를 기다리는 일이라 응답 뒤로 미룬다(`delivery.py`).
    """
    tracked = track_error(request, exc)
    _later(request, lambda: _alert_about(request, exc, correlation_id, tracked=tracked))


def _later(request: Request, send: Callable[[], None]) -> None:
    """응답을 붙들지 않고 보낸다. 줄이 없는 앱(시험)에서는 그 자리에서 보낸다."""
    reports = getattr(request.app.state, "reports", None)
    if reports is None:
        send()
    else:
        reports.submit(send)


def report_stream_error(request: Request, exc: Exception) -> None:
    """중앙 핸들러에 닿지 않는 오류를 남기고 알린다 — 응답이 시작된 뒤 터졌거나, 대신 답을 냈거나.

    중앙 핸들러는 응답이 시작되기 전의 오류만 본다. 검색은 늘 흐름으로 답하므로, 여기서 알리지 않으면
    **가장 많이 쓰이는 기능의 고장만** 알림이 오지 않는다.
    """
    if isinstance(exc, AppError) and exc.http_status < SERVER_ERROR:
        return
    correlation_id = get_correlation_id(request)
    if connection_was_lost(exc) or isinstance(exc, StorageUnavailableError):
        _count_for_the_daily_digest(request, exc, correlation_id)
        return
    _report(request, exc, correlation_id)


def search_stream_error(exc: Exception) -> AISearchStreamError:
    """이미 시작된 스트림의 오류. 내부 예외 내용은 전송하지 않는다."""
    if isinstance(exc, AppError):
        return AISearchStreamError(code=exc.code, detail=exc.detail, status=exc.http_status)
    logger.error("ai_search_stream_failed error_type=%s", type(exc).__name__)
    return AISearchStreamError(
        code="INTERNAL_ERROR", detail="검색 중 오류가 발생했습니다.", status=500
    )
