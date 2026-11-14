"""
요청별 상관관계 ID(correlation id) — 생성 미들웨어와 읽기 헬퍼.

역할/범위: 요청마다 `uuid4()`를 하나 생성해 `request.state.correlation_id`에 저장하고, 그 값을 다시
읽는 방법을 제공한다. 상관관계 ID를 응답 바디/헤더에 어떻게 싣는지는 `src/api/errors/`가 정한다.
클라이언트가 보고한 에러를 서버 로그에서 이 ID로 바로 찾는 것이 목적이다.

헤더 전파(요청 헤더로 들어온 trace id를 재사용하는 것 등)는 하지 않는다 — 이 저장소는 API 서버가
하나뿐이라 서비스 간 분산 트레이싱이 필요 없다(필요해지면 그때 확장).
"""

import uuid
from collections.abc import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from src.shared.identifiers import UNKNOWN_CORRELATION_ID as _UNKNOWN_CORRELATION_ID

#: 값이 없을 때 적는 글자. 공용 계층이 소유한다 — 서비스도 이 값을 쓰는데, 서비스가
#: 미들웨어를 역참조하면 의존 방향이 뒤집힌다.
UNKNOWN_CORRELATION_ID = _UNKNOWN_CORRELATION_ID


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.correlation_id = str(uuid.uuid4())
        return await call_next(request)


def get_correlation_id(request: Request) -> str:
    """미들웨어가 요청 시작 시점에 채워둔 값을 읽는다. 미들웨어가 실행되지 않은 경로(예: 미들웨어
    등록 없이 요청 객체를 직접 만들어 쓰는 테스트)라면 `"unknown"`으로 방어한다."""
    return getattr(request.state, "correlation_id", UNKNOWN_CORRELATION_ID)
