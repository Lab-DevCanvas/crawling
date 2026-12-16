"""요청 식별자가 **하나로 이어지는지** 본다.

## 왜 이 시험이 필요한가

이 서버는 요청마다 식별자를 만드는 자리가 둘이었다. 검색 서비스가 만드는 것은 성공 로그·단계
기록·응답 본문에 들어가고, 미들웨어가 만드는 것은 **오류 응답과 오류 로그에만** 들어갔다. 둘을
함께 적는 곳이 없으면, 사용자가 신고한 오류 식별자로 그 요청이 어느 단계에서 무엇을 했는지 찾을
수 없다 — 기록은 있는데 이을 수 없는 상태다.

지금은 **같은 값을 쓴다**: 라우터가 미들웨어의 식별자를 검색에 넘기고, 검색은 받은 것이 있으면
그것을 쓴다. 둘을 잇는 일이 "두 값을 한 줄에 적기"에서 "값을 하나로 두기"로 바뀌었다.

이 연결은 눈에 보이는 기능이 아니라서 조용히 끊어진다(라우터에서 인자 하나를 빼면 끝이다).
그래서 기계가 본다.
"""

import ast

from starlette.requests import Request

from src.api.middleware.correlation import UNKNOWN_CORRELATION_ID, get_correlation_id

_CORRELATION = "11111111-2222-3333-4444-555555555555"

ROUTER = "src/api/routers/ai.py"


def _router_source() -> str:
    from pathlib import Path

    return (Path(__file__).resolve().parents[2] / ROUTER).read_text(encoding="utf-8")


def test_the_search_route_hands_the_correlation_id_to_the_search():
    """빠뜨리면 검색이 자기 식별자를 새로 만들고, 오류 식별자로는 그 요청을 찾을 수 없다."""
    source = _router_source()

    assert "request_id=get_correlation_id(http_request)" in source


def test_the_streaming_route_hands_over_the_same_identifier():
    """스트림 경로는 응답 본문이 조각으로 나가므로 **로그만이 유일한 단서**다."""
    source = _router_source()
    call = next(
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "search_stream"
    )
    stream_call = ast.unparse(call)

    assert "get_correlation_id(http_request)" in stream_call


def test_a_request_without_the_middleware_reads_as_unknown():
    """미들웨어를 거치지 않은 경로에서도 **값이 있어야** 한다 — 없으면 그 자리에서 터진다."""
    request = Request({"type": "http", "headers": [], "method": "POST", "path": "/ai/search"})

    assert get_correlation_id(request) == UNKNOWN_CORRELATION_ID


def test_the_middleware_puts_a_real_identifier_on_the_request():
    """그 값이 곧 검색의 식별자이므로, 미들웨어가 채우지 않으면 **모든 요청이 같은 이름**이 된다.

    그러면 기록이 한 식별자 아래 섞여 "그 요청"을 꺼낼 수 없다.
    """
    from src.api.middleware.correlation import CorrelationIdMiddleware

    seen: list[str] = []

    class _App:
        async def __call__(self, scope, receive, send):
            seen.append(getattr(Request(scope).state, "correlation_id", ""))
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b""})

    import asyncio

    middleware = CorrelationIdMiddleware(_App())

    async def drive() -> None:
        scope = {
            "type": "http",
            "headers": [],
            "method": "GET",
            "path": "/health",
            "state": {},
        }
        await middleware(scope, _receive, _send)

    async def _receive():
        return {"type": "http.request", "body": b""}

    async def _send(message):
        return None

    asyncio.run(drive())

    assert seen and seen[0] and seen[0] != UNKNOWN_CORRELATION_ID
