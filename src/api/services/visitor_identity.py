"""이 요청을 누구의 것으로 셀 것인가 — 같은 사람에게 같은 번호를 준다.

이벤트를 만들고 보내는 일은 하지 않는다(`src/api/services/request_analytics.py`). 번호는 **세는 데만**
쓴다. 권한을 주는 판정이 아니므로 세션이 살아 있는지 묻지 않고, 본문은 접근 토큰을 확인한 요청에서만
읽는다.

앞의 것부터 본다.

1. 접근 토큰의 계정. 만료됐으면 갱신 토큰의 계정.
2. 화면이 붙인 브라우저 식별자.
3. 방문자 쿠키. 로그인하면 값이 계정으로 바뀌어, 로그아웃한 뒤에도 같은 번호로 이어진다.
4. AI 검색이면 대화 식별자. 검색을 받는 기계에는 계정도 접속 주소도 오지 않는다.
5. 쿠키 없이 온 브라우저. 처음이면 새 번호를 만들어 쿠키로 준다. 쿠키를 받지 않는 브라우저는 접속
   주소와 브라우저 이름을 비밀값으로 섞은 번호를 쓴다. 주소와 브라우저가 모두 같은 두 사람은 하나로 세어진다.

프로그램과 로봇은 익명이다. 브라우저가 추적을 거부했으면(`Sec-GPC`, `DNT`) 3과 5를 쓰지 않는다.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import replace
from typing import Any, Final
from uuid import UUID, uuid4

from src.core.ports.product_analytics import Visitor, VisitorSource

#: 브라우저 도구는 줄표를 넣고 계정 번호에는 줄표가 없다.
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}|[0-9a-f]{32}")

#: 새 번호를 준 뒤 이 시간 안에 쿠키 없이 온 같은 브라우저의 요청은 함께 열린 요청으로 본다. 화면 하나가
#: 여러 요청을 한꺼번에 보내므로, 첫 쿠키가 저장되기 전의 요청도 같은 번호여야 한다.
TOGETHER_SECONDS: Final = 60.0
#: 기억하는 브라우저 수의 상한.
RECENT_LIMIT: Final = 5000


def as_uuid(raw: object) -> str:
    """무작위 식별자 모양이면 그 값, 아니면 빈 글자. 아무 글이나 우리 집계에 적을 수 없게 한다."""
    value = str(raw or "").strip().lower()
    return value if _UUID.fullmatch(value) else ""


class NewcomerNumbers:
    """쿠키 없이 온 브라우저의 번호. 프로세스 안에서만 기억한다."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._recent: OrderedDict[str, tuple[str, float]] = OrderedDict()

    def number(self, fingerprint: str) -> tuple[str, VisitorSource]:
        """처음이면 새 번호, 방금 준 것이면 그 번호, 쿠키를 돌려주지 않는 브라우저면 지문이다."""
        now = self._clock()
        with self._lock:
            given = self._recent.get(fingerprint)
            if given is None:
                given = (str(uuid4()), now)
                self._recent[fingerprint] = given
                if len(self._recent) > RECENT_LIMIT:
                    self._recent.popitem(last=False)
        if now - given[1] <= TOGETHER_SECONDS:
            return given[0], VisitorSource.COOKIE
        return fingerprint, VisitorSource.NETWORK


_newcomers = NewcomerNumbers()


def _account(token: str, *, refresh: bool = False) -> str:
    """서명과 종류가 맞는 토큰의 계정. 확인할 수 없으면 빈 글자다."""
    from src.api.deps import get_token_codec
    from src.core.ports.token_codec import TokenKind

    if not token:
        return ""
    try:
        claims = get_token_codec().verify(token)
    except Exception:  # noqa: BLE001 - 만료·위조이거나 인증이 설정되지 않은 서버다
        return ""
    expected = TokenKind.REFRESH if refresh else TokenKind.ACCESS
    return claims.account_id if claims.kind is expected else ""


def _fingerprint(request: Any) -> str:
    """접속 주소와 브라우저 이름을 섞은 번호. 비밀값이 없으면 되돌려 맞춰 볼 수 있어 만들지 않는다."""
    from src.shared.config import get_settings

    secret = get_settings().jwt_secret
    # 앞단이 마지막 칸에 실제로 접속한 주소를 적는다. 그 앞의 칸은 부른 쪽이 마음대로 적을 수 있다.
    address = str(request.headers.get("x-forwarded-for") or "").split(",")[-1].strip()
    if not secret or not address:
        return ""
    language = request.headers.get("accept-language") or ""
    source = "\n".join(("visitor", address, request.headers.get("user-agent") or "", language))
    digest = hmac.new(secret.encode(), source.encode(), hashlib.sha256).digest()
    return str(UUID(bytes=digest[:16], version=4))


def refuses_tracking(request: Any) -> bool:
    """브라우저가 추적을 거부한다고 밝혔는가."""
    return "1" in (request.headers.get("sec-gpc"), request.headers.get("dnt"))


def resolve_visitor(request: Any, *, browser: bool) -> Visitor:
    """토큰·머리말·쿠키·접속 정보로 방문자를 정한다. 대화 식별자는 `from_conversation()`이 본다."""
    from src.api.auth.transport import (
        extract_visitor,
        peek_access_token,
        peek_refresh_token,
    )

    session = as_uuid(request.headers.get("x-posthog-session-id"))
    tool = as_uuid(request.headers.get("x-posthog-distinct-id"))
    cookie, cookie_is_account = extract_visitor(request)
    cookie = as_uuid(cookie)
    if account := _account(peek_access_token(request)):
        return Visitor(
            account_id=account,
            device_id=tool,
            session_id=session,
            source=VisitorSource.ACCOUNT,
            # 다른 계정의 번호가 남아 있으면 합치지 않는다. 두 사람이 하나가 된다.
            earlier_id="" if cookie_is_account else cookie,
        )
    if account := _account(peek_refresh_token(request), refresh=True):
        return Visitor(device_id=account, session_id=session, source=VisitorSource.ACCOUNT)
    if tool:
        return Visitor(device_id=tool, session_id=session, source=VisitorSource.BROWSER_TOOL)
    if refuses_tracking(request):
        return Visitor()
    if cookie:
        return Visitor(device_id=cookie, session_id=session, source=VisitorSource.COOKIE)
    if browser and (fingerprint := _fingerprint(request)):
        number, source = _newcomers.number(fingerprint)
        return Visitor(device_id=number, session_id=session, source=source)
    return Visitor()


def from_conversation(visitor: Visitor, body: object) -> Visitor:
    """검색 요청의 대화 식별자를 번호로 쓴다. 로그인한 사람이 그 대화를 저장하면 계정에 합쳐진다."""
    raw = body.get("conversation_id") if isinstance(body, dict) else None
    number = as_uuid(raw)
    if visitor.id or not number:
        return visitor
    return replace(visitor, device_id=number, source=VisitorSource.CONVERSATION)


def remember_visitor(request: Any, response: Any, visitor: Visitor) -> None:
    """다음 요청도 같은 번호가 되게 쿠키를 심는다. 이미 맞거나 심으면 안 되는 응답이면 두고 간다."""
    from src.api.auth.cookies import attach_visitor, sets_visitor
    from src.api.auth.transport import extract_visitor
    from src.shared.config import get_settings

    signed_in = visitor.source is VisitorSource.ACCOUNT
    if not signed_in and visitor.source is not VisitorSource.COOKIE:
        return
    number, is_account = extract_visitor(request)
    # 로그인하지 않은 요청은 계정 번호라는 표시를 지우지 않는다. 지우면 다음에 로그인한 다른 계정에 합쳐진다.
    if refuses_tracking(request) or (number == visitor.id and is_account >= signed_in):
        return
    # 여럿이 나누어 쓰는 저장소에 담기는 응답에 심으면 한 사람의 번호가 다른 사람에게 간다.
    if "public" in str(response.headers.get("cache-control") or "") or sets_visitor(response):
        return
    attach_visitor(
        response,
        visitor.id,
        is_account=signed_in,
        cross_site=get_settings().oauth_cookie_cross_site,
    )
