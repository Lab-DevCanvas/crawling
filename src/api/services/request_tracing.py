"""요청 하나의 걸린 시간을 성능 추적 서비스에 남긴다.

제품 분석(`src/api/services/request_analytics.py`)과 나눈 이유: 그쪽은 **사람의 사용**을 세고(로그인한
사람의 본문까지), 이쪽은 **서버의 느림**을 본다(본문 없이 시간만). 같은 함수에 두면 한쪽을 끌 때
다른 쪽도 꺼진다.

걸음 모으기(`src/shared/observability/trail.py`)도 여기서 시작한다. 요청의 저장소·바깥 호출이 걸린 시간의
구간이 되고, 오류가 나면 중앙 핸들러가 같은 걸음을 오류 추적에 넘긴다.

수단은 앱 상태(`app.state.tracer`)에서 꺼낸다 — 값이 없으면(주소가 비었다) 통과시키기만 한다. 누구의
요청인지는 제품 분석이 이미 정한 값(`visitor_of()`)을 읽는다. 여기서 토큰을 다시
풀면 요청마다 서명 확인이 두 번 돈다.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any

from src.api.middleware.correlation import get_correlation_id
from src.api.services.request_analytics import (
    COUNTED_METHODS,
    client_kind,
    is_stream,
    route_template,
    visitor_of,
    when_done,
)
from src.api.services.request_audit import QUIET_PATHS, SERVER_ERROR
from src.shared.config.product_events import UNMATCHED_ROUTE
from src.shared.errors.storage import StorageUnavailableError, connection_was_lost
from src.shared.observability import trail


async def trace_requests(request: Any, call_next: Callable[[Any], Awaitable[Any]]) -> Any:
    """경로 틀·메서드·상태·걸린 시간을 남긴다. 상태 확인처럼 조용한 경로는 남기지 않는다."""
    tracer = getattr(request.app.state, "tracer", None)
    if tracer is None or request.method not in COUNTED_METHODS or request.url.path in QUIET_PATHS:
        return await call_next(request)
    request.state.trail = steps = trail.begin()
    started = time.time()

    def record(status: int) -> None:
        # 라우터에 없는 경로는 뺀다. 주소를 훑는 프로그램의 요청이라 느린 경로를 찾는 데 쓸 수 없고
        # 한도만 먹는다.
        route, visitor = route_template(request), visitor_of(request)
        if route == UNMATCHED_ROUTE:
            return
        tracer.record_request(
            route=route,
            method=request.method,
            status=status,
            started_at=started,
            finished_at=time.time(),
            trace_id=get_correlation_id(request),
            tags={
                "machine": str(getattr(request.app.state, "machine_role", "") or "unknown"),
                # 사람이 느낀 시간만 골라 보게 한다. 패키지 검사 프로그램이 1분에 수백 번 부르면
                # 그 분의 시간이 전체 분포를 끌어올린다.
                "client_kind": client_kind(str(request.headers.get("user-agent", ""))),
                # 화면 서버를 거친 사람의 요청은 이름이 프로그램이다. 방문자를 어떻게 알았는지로 가른다.
                "known_by": visitor.source.value,
                **({"visitor": visitor.id} if visitor.id else {}),
            },
            trail=tuple(steps),
        )

    try:
        response = await call_next(request)
    except BaseException as error:
        # 터진 요청도 남긴다 — 느려서 끊긴 요청이 바로 찾고 싶은 것이다. 응답은 바깥에서 만들어지므로
        # 바깥이 낼 코드를 같은 판정으로 적는다.
        lost = isinstance(error, Exception) and connection_was_lost(error)
        record(StorageUnavailableError.http_status if lost else SERVER_ERROR)
        raise
    if is_stream(response):
        response.body_iterator = when_done(
            response.body_iterator, lambda: record(response.status_code)
        )
    else:
        record(response.status_code)
    return response
