"""요청 하나의 걸린 시간을 성능 추적 서비스에 남긴다.

제품 분석(`src/api/services/request_analytics.py`)과 나눈 이유: 그쪽은 **사람의 사용**을 세고(로그인한
사람의 본문까지), 이쪽은 **서버의 느림**을 본다(본문 없이 시간만). 같은 함수에 두면 한쪽을 끌 때
다른 쪽도 꺼진다.

수단은 앱 상태(`app.state.tracer`)에서 꺼낸다 — 값이 없으면(주소가 비었다) 통과시키기만 한다. 누구의
요청인지는 제품 분석이 이미 정한 값(`request.state.analytics_account_id`)을 읽는다. 여기서 토큰을 다시
풀면 요청마다 서명 확인이 두 번 돈다.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any

from src.api.middleware.correlation import get_correlation_id
from src.api.services.request_analytics import COUNTED_METHODS, route_template
from src.api.services.request_audit import QUIET_PATHS, SERVER_ERROR


async def trace_requests(request: Any, call_next: Callable[[Any], Awaitable[Any]]) -> Any:
    """경로 틀·메서드·상태·걸린 시간을 남긴다. 상태 확인처럼 조용한 경로는 남기지 않는다."""
    tracer = getattr(request.app.state, "tracer", None)
    if tracer is None or request.method not in COUNTED_METHODS or request.url.path in QUIET_PATHS:
        return await call_next(request)
    started = time.time()
    status = SERVER_ERROR
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        # 터진 요청도 남긴다 — 느려서 끊긴 요청이 바로 찾고 싶은 것이다.
        account = str(getattr(request.state, "analytics_account_id", "") or "")
        tracer.record_request(
            route=route_template(request),
            method=request.method,
            status=status,
            started_at=started,
            finished_at=time.time(),
            trace_id=get_correlation_id(request),
            tags={
                "machine": str(getattr(request.app.state, "machine_role", "") or "unknown"),
                **({"account": account} if account else {}),
            },
        )
