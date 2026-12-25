"""API 호출 하나를 제품 분석 이벤트로 남긴다.

감사 기록(`src/api/services/request_audit.py`)과 나눈 이유: 감사는 우리 저장소에서 사건 하나를
되짚는 기록이라 실제 경로를 담는다. 이쪽은 바깥으로 나가므로 **경로 틀**만 담는다. 같은 함수에 두면
한쪽에 더한 값이 다른 쪽으로 나간다.

누구의 요청인지는 `src/api/services/visitor_identity.py`가 정하고, 여기서는 그 답을 요청에 한 번 묶는다
(`request.state.visitor`). 본문은 로그인한 요청의 것만 넘긴다. 가리는 일은 보내는 쪽이 한다.

라우터에 없는 경로로 온 요청은 남기지 않는다. 우리 화면은 그런 경로를 부르지 않고, 주소를 훑는 프로그램이
하루 수백 건씩 부른다 — 섞이면 사용량이 그만큼 부풀어 보인다. 감사 기록에는 남는다.

미들웨어 폴더가 아니라 서비스에 두는 이유와 앱 상태에서 수단을 꺼내는 이유는 감사 기록과 같다.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Any

from src.api.services.request_audit import QUIET_PATHS, SERVER_ERROR
from src.api.services.visitor_identity import (
    as_uuid,
    claim,
    from_conversation,
    refuses_tracking,
    remember_visitor,
    resolve_visitor,
)
from src.core.ports.product_analytics import ProductAnalyticsPort, Visitor
from src.shared.config.product_events import TEXT_LIMIT, UNMATCHED_ROUTE
from src.shared.errors.storage import StorageUnavailableError, connection_was_lost

logger = logging.getLogger("taco_infocroll.api")

#: 세는 메서드. 사전 요청(OPTIONS)은 브라우저가 스스로 보내는 것이라 사용량이 아니다.
COUNTED_METHODS: tuple[str, ...] = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE")

#: 이보다 큰 본문은 크기만 남긴다. 보내기를 기다리는 동안 메모리에 쌓이는 양을 묶는다. 앞부분을 잘라
#: 보내지 않는 이유: 잘린 글은 JSON이 아니라 이름을 보고 가릴 수 없다.
BODY_LIMIT_BYTES = 32 * 1024

#: 본문을 아예 넘기지 않는 경로. 자격증명을 주고받는 것이 그 경로의 일이라 가리는 규칙에 맡기지 않는다.
BODILESS_PREFIXES: tuple[str, ...] = ("/auth/",)

#: 대화 식별자가 본문에 실려 오는 경로.
SEARCH_PREFIX = "/ai/search"


#: 부른 쪽의 종류를 가르는 이름 조각. 사람이 쓰는 화면과 프로그램을 나누어 센다.
_BOTS = re.compile(r"bot|crawl|spider|slurp|preview|facebookexternalhit|headless", re.IGNORECASE)


def client_kind(user_agent: str) -> str:
    """부른 쪽이 브라우저인가, 검색 로봇인가, 프로그램인가."""
    if _BOTS.search(user_agent):
        return "bot"
    return "browser" if user_agent.startswith("Mozilla/") else "program"


def visitor_of(request: Any) -> Visitor:
    """이 요청을 보낸 쪽. 아직 정하지 않았거나 모르면 빈 값이다."""
    found = getattr(request.state, "visitor", None)
    return found if isinstance(found, Visitor) else Visitor()


def route_template(request: Any) -> str:
    """요청이 닿은 경로의 틀. 라우터에 없는 경로는 **실제 경로를 적지 않는다.**"""
    path = getattr(request.scope.get("route"), "path", None)
    return path if isinstance(path, str) and path else UNMATCHED_ROUTE


def analytics_of(request: Any) -> ProductAnalyticsPort | None:
    """이 요청의 이벤트를 남길 수단. 누구인지 아는 요청이면 그 방문자의 것이다."""
    analytics = getattr(request.app.state, "analytics", None)
    visitor = visitor_of(request)
    return analytics.for_visitor(visitor) if analytics is not None and visitor.id else analytics


@dataclass
class _Call:
    """기록할 호출 하나. 응답이 끝날 때까지 채워 간다."""

    request: Any
    started: float
    request_body: object = None
    response_body: object = None
    status: int = SERVER_ERROR
    latency_ms: int = 0

    def answered(self, status: int) -> None:
        self.status = status
        self.latency_ms = int((time.perf_counter() - self.started) * 1000)


async def measure_requests(request: Any, call_next: Callable[[Any], Awaitable[Any]]) -> Any:
    """요청 하나의 경로 틀·메서드·상태·걸린 시간을 남긴다. 수단이 없으면 통과시키기만 한다."""
    if (
        getattr(request.app.state, "analytics", None) is None
        or request.method not in COUNTED_METHODS
        or request.url.path in QUIET_PATHS
    ):
        return await call_next(request)
    visitor = request.state.visitor = await _who(request)
    # 오류 핸들러는 제품 분석을 모른다. 알림에 적을 값만 요청에 실어 둔다. 식별자는 **식별 수준이
    # 허락한 것**이라 분석이 정한 값을 쓴다.
    bound = analytics_of(request)
    request.state.visitor_id = bound.visitor_id if bound is not None else ""
    request.state.visitor_links = bound.links() if bound is not None else {}
    if bound is not None and visitor.earlier_id:
        _absorb(bound, visitor.earlier_id, visitor.account_id)
    reads_bodies = bool(visitor.account_id) and not request.url.path.startswith(BODILESS_PREFIXES)
    call = _Call(request, time.perf_counter())
    if reads_bodies:
        call.request_body = await _request_body(request)
    try:
        response = await call_next(request)
    except Exception as error:
        # 터진 요청의 응답은 이 함수 바깥에서 만들어진다. 바깥이 낼 코드를 같은 판정으로 적는다.
        lost = connection_was_lost(error)
        call.answered(StorageUnavailableError.http_status if lost else SERVER_ERROR)
        _track(call)
        raise
    call.answered(response.status_code)
    # 식별 수준이 허락한 번호가 아니면 쿠키도 심지 않는다.
    if visitor.id and request.state.visitor_id == visitor.id:
        _remember(request, response, visitor)
    if reads_bodies and _is_json(response.headers.get("content-type")):
        response.body_iterator = _recorded(response.body_iterator, call)
    elif is_stream(response):
        response.body_iterator = when_done(response.body_iterator, lambda: _finish(call))
    else:
        _track(call)
    return response


async def _who(request: Any) -> Visitor:
    """누구의 요청인가. 정하지 못하면 익명으로 두고 요청은 그대로 처리한다."""
    try:
        kind = client_kind(str(request.headers.get("user-agent", "")))
        visitor = resolve_visitor(request, browser=kind == "browser")
        if (
            not visitor.id
            and request.url.path.startswith(SEARCH_PREFIX)
            and kind != "bot"
            and not refuses_tracking(request)
        ):
            visitor = from_conversation(visitor, await _request_body(request))
        return visitor
    except Exception as error:  # noqa: BLE001 - 분석 실패가 요청을 깨뜨리지 않는다
        logger.warning("방문자를 정하지 못했다: %s", type(error).__name__)
        return Visitor()


def _remember(request: Any, response: Any, visitor: Visitor) -> None:
    """쿠키를 심는다. 실패해도 응답은 그대로 나간다."""
    try:
        remember_visitor(request, response, visitor)
    except Exception as error:  # noqa: BLE001 - 분석 실패가 요청을 깨뜨리지 않는다
        logger.warning("방문자 쿠키를 심지 못했다: %s", type(error).__name__)


def _absorb(analytics: ProductAnalyticsPort, earlier_id: str, account_id: str) -> None:
    """앞선 번호를 계정에 **한 번만** 합친다. 실패해도 요청으로 전하지 않는다."""
    try:
        if claim(earlier_id, account_id):
            analytics.absorb(earlier_id)
    except Exception as error:  # noqa: BLE001 - 분석 실패가 요청을 깨뜨리지 않는다
        logger.warning("앞선 번호를 합치지 못했다: %s", type(error).__name__)


def absorb_conversations(request: Any, conversation_ids: Iterable[str]) -> None:
    """로그인한 사람이 저장한 대화의 검색을 그 사람의 것으로 합친다.

    검색을 받는 기계는 계정을 모르므로 대화 식별자로 이벤트를 남긴다. 그 대화가 누구의 것인지는 저장할 때
    처음 드러난다.
    """
    analytics = analytics_of(request)
    account = visitor_of(request).account_id
    if analytics is None or not account or refuses_tracking(request):
        return
    for raw in conversation_ids:
        if number := as_uuid(raw):
            _absorb(analytics, number, account)


def is_stream(response: Any) -> bool:
    """조금씩 흘려보내는 응답(SSE)인가. 머리말이 나간 때가 아니라 **다 보낸 때**가 끝난 때다."""
    return (response.headers.get("content-type") or "").startswith("text/event-stream")


async def when_done(body: AsyncIterator[bytes], done: Callable[[], None]) -> AsyncIterator[bytes]:
    """응답을 그대로 흘려보내고, 끝나거나 끊기면 한 번 부른다."""
    try:
        async for chunk in body:
            yield chunk
    finally:
        done()


def _finish(call: _Call) -> None:
    """흐름 응답이 끝난 때를 걸린 시간으로 적고 남긴다."""
    call.answered(call.status)
    _track(call)


def _is_json(content_type: str | None) -> bool:
    """흐름 응답(SSE)과 파일은 담지 않는다."""
    return (content_type or "").split(";")[0].strip() == "application/json"


async def _request_body(request: Any) -> object:
    """요청 본문. 상한을 넘거나 크기를 모르면 읽지 않는다."""
    size = str(request.headers.get("content-length", ""))
    if not _is_json(request.headers.get("content-type")) or not size.isdigit():
        return None
    if int(size) > BODY_LIMIT_BYTES:
        return _too_large(int(size))
    return _parsed(await request.body(), int(size))


def _too_large(size: int) -> dict[str, object]:
    return {"truncated": True, "size_bytes": size}


def _parsed(raw: bytes, size: int) -> object:
    """본문을 JSON으로 읽는다. 상한을 넘었으면 크기만 남긴다."""
    if size > BODY_LIMIT_BYTES:
        return _too_large(size)
    try:
        value = json.loads(raw) if raw else None
    except (ValueError, RecursionError):
        # 지나치게 깊이 겹친 본문은 ValueError가 아니라 RecursionError로 실패한다.
        return None
    return value if isinstance(value, dict | list | str) else None


async def _recorded(body: AsyncIterator[bytes], call: _Call) -> AsyncIterator[bytes]:
    """응답을 그대로 흘려보내며 앞부분을 모은다. 응답이 끝나거나 끊기면 이벤트를 남긴다."""
    kept, size = bytearray(), 0
    try:
        async for chunk in body:
            size += len(chunk)
            if len(kept) <= BODY_LIMIT_BYTES:
                kept += chunk
            yield chunk
    finally:
        call.response_body = _parsed(bytes(kept), size)
        _track(call)


def _track(call: _Call) -> None:
    """한 건을 남긴다. 구현이 약속을 어겨 예외를 올려도 요청으로 전하지 않는다."""
    try:
        analytics = analytics_of(call.request)
        route = route_template(call.request)
        if analytics is None or route == UNMATCHED_ROUTE:
            return
        user_agent = str(call.request.headers.get("user-agent", ""))[:TEXT_LIMIT]
        analytics.track(
            "api.request",
            {
                "route": route,
                "method": call.request.method,
                "status_code": call.status,
                "latency_ms": call.latency_ms,
                "trace_id": str(getattr(call.request.state, "correlation_id", "") or "none"),
                "client_kind": client_kind(user_agent),
                "known_by": visitor_of(call.request).source.value,
                "user_agent": user_agent,
                "request_body": call.request_body,
                "response_body": call.response_body,
            },
        )
    except Exception as error:  # noqa: BLE001 - 분석 실패가 요청을 깨뜨리지 않는다
        logger.warning("제품 이벤트를 남기지 못했다: %s", type(error).__name__)
