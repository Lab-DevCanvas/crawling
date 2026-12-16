"""API 호출 하나를 제품 분석 이벤트로 남긴다.

감사 기록(`src/api/services/request_audit.py`)과 나눈 이유: 감사는 우리 저장소에서 사건 하나를
되짚는 기록이라 실제 경로와 추적 식별자를 담는다. 이쪽은 바깥으로 나가는 집계라 **경로 틀**만 담는다.
같은 함수에 두면 한쪽에 더한 값이 다른 쪽으로 나간다.

미들웨어 폴더가 아니라 서비스에 두는 이유와 앱 상태에서 수단을 꺼내는 이유는 감사 기록과 같다.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from src.api.services.request_audit import QUIET_PATHS, SERVER_ERROR
from src.core.ports.product_analytics import ProductAnalyticsPort
from src.shared.config.product_events import UNMATCHED_ROUTE
from src.shared.errors.storage import StorageUnavailableError, connection_was_lost

logger = logging.getLogger("taco_infocroll.api")

#: 세는 메서드. 사전 요청(OPTIONS)은 브라우저가 스스로 보내는 것이라 사용량이 아니다.
COUNTED_METHODS: tuple[str, ...] = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE")


def route_template(request: Any) -> str:
    """요청이 닿은 경로의 틀. 라우터에 없는 경로는 **실제 경로를 적지 않는다.**"""
    path = getattr(request.scope.get("route"), "path", None)
    return path if isinstance(path, str) and path else UNMATCHED_ROUTE


async def measure_requests(request: Any, call_next: Callable[[Any], Awaitable[Any]]) -> Any:
    """요청 하나의 경로 틀·메서드·상태·걸린 시간을 남긴다. 수단이 없으면 통과시키기만 한다."""
    analytics = getattr(request.app.state, "analytics", None)
    if (
        analytics is None
        or request.method not in COUNTED_METHODS
        or request.url.path in QUIET_PATHS
    ):
        return await call_next(request)
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception as error:
        # 터진 요청의 응답은 이 함수 바깥에서 만들어진다. 바깥이 낼 코드를 같은 판정으로 적는다.
        lost = connection_was_lost(error)
        _track(
            analytics,
            request,
            StorageUnavailableError.http_status if lost else SERVER_ERROR,
            started,
        )
        raise
    _track(analytics, request, response.status_code, started)
    return response


def _track(analytics: ProductAnalyticsPort, request: Any, status: int, started: float) -> None:
    """한 건을 남긴다. 구현이 약속을 어겨 예외를 올려도 요청으로 전하지 않는다."""
    try:
        analytics.track(
            "api.request",
            {
                "route": route_template(request),
                "method": request.method,
                "status_code": status,
                "latency_ms": int((time.perf_counter() - started) * 1000),
            },
        )
    except Exception as error:  # noqa: BLE001 - 분석 실패가 요청을 깨뜨리지 않는다
        logger.warning("제품 이벤트를 남기지 못했다: %s", type(error).__name__)
