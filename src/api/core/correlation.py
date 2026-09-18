"""
요청별 상관관계 ID(correlation id) 미들웨어.

역할/범위: 이 저장소에는 기존에 요청 추적 ID가 전혀 없었다(GraphNode는 `traceparent` 헤더를 읽는
미들웨어가 있지만, 그 정도 분산 트레이싱 인프라는 이번 범위가 아니다 — `src/api/errors.py` 모듈
docstring 참고). 여기서는 최소한으로, 요청마다 `uuid4()`를 하나 생성해 `request.state.correlation_id`에
저장한다. `src/api/errors.py`의 예외 핸들러들이 이 값을 읽어 에러 응답 바디(`correlationId`)와 로그
라인에 함께 싣는다 — 클라이언트가 보고한 에러를 서버 로그에서 correlationId로 바로 찾을 수 있다.

헤더 전파(요청 헤더로 들어온 traceparent/X-Request-Id를 재사용하는 것 등)는 하지 않는다 — 이
프로젝트는 API 서버 하나뿐이라 서비스 간 분산 트레이싱이 필요 없다(필요해지면 그때 확장).
"""

import uuid
from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.correlation_id = str(uuid.uuid4())
        return await call_next(request)
