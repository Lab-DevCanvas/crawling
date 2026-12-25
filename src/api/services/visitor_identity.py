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

프로그램과 로봇은 익명이다. 다만 대화 식별자를 보낸 프로그램은 화면 서버일 수 있어 4로 센다. 브라우저가
추적을 거부했으면(`Sec-GPC`, `DNT`) 3~5를 쓰지 않고, 로그인 전의 행동도 합치지 않는다.

**번호 하나는 계정 하나에만 합친다.** 합친 것은 되돌릴 수 없고, 두 계정에 합치면 두 사람이 하나가 된다.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Final
from uuid import UUID, uuid4

from src.core.ports.product_analytics import Visitor, VisitorSource

#: 줄표가 있는 것만 받는다. 계정 번호에는 줄표가 없어, 남의 계정 번호를 밖에서 적어 넣을 수 없다.
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")

#: 새 번호를 준 뒤 이 시간 안에 쿠키 없이 온 같은 브라우저의 요청은 함께 열린 요청으로 본다. 화면 하나가
#: 여러 요청을 한꺼번에 보내므로, 첫 쿠키가 저장되기 전의 요청도 같은 번호여야 한다.
TOGETHER_SECONDS: Final = 60.0
#: 기억하는 브라우저 수의 상한.
RECENT_LIMIT: Final = 5000
#: 어느 계정에 합쳤는지 기억하는 번호 수의 상한.
CLAIM_LIMIT: Final = 10_000


def as_uuid(raw: object) -> str:
    """무작위 식별자 모양이면 그 값, 아니면 빈 글자. 아무 글이나 우리 집계에 적을 수 없게 한다."""
    value = str(raw or "").strip().lower()
    return value if _UUID.fullmatch(value) else ""


@dataclass
class _Given:
    """브라우저 하나에 준 번호."""

    number: str
    at: float
    #: 쿠키를 돌려주지 않아 지문으로 세기로 한 브라우저인가. 한 번 정하면 바꾸지 않는다.
    settled: bool = False


class NewcomerNumbers:
    """쿠키 없이 온 브라우저의 번호. 프로세스 안에서만 기억한다."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._recent: OrderedDict[str, _Given] = OrderedDict()

    def number(self, fingerprint: str) -> tuple[str, VisitorSource]:
        """처음이면 새 번호, 방금 준 것이면 그 번호, 쿠키를 돌려주지 않는 브라우저면 지문이다."""
        now = self._clock()
        with self._lock:
            given = self._recent.get(fingerprint)
            if given is None:
                given = self._recent[fingerprint] = _Given(str(uuid4()), now)
                if len(self._recent) > RECENT_LIMIT:
                    self._recent.popitem(last=False)
            fresh = now - given.at <= TOGETHER_SECONDS
            if fresh and not given.settled:
                return given.number, VisitorSource.COOKIE
            given.settled = True
            if not fresh:
                given.number, given.at = str(uuid4()), now
        return fingerprint, VisitorSource.NETWORK

    def next_number(self, fingerprint: str) -> str:
        """지문으로 센 브라우저에 심을 번호. 같은 망의 다른 사람이 쿠키를 받는 브라우저일 수 있다."""
        with self._lock:
            given = self._recent.get(fingerprint)
            return given.number if given else ""

    def forget(self, number: str) -> None:
        """계정에 합친 번호를 다시 주지 않는다."""
        with self._lock:
            for given in self._recent.values():
                if given.number == number:
                    given.number = str(uuid4())
                    break


_newcomers = NewcomerNumbers()


class Claims:
    """어느 번호를 어느 계정에 합쳤는가. 프로세스 안에서만 기억한다.

    다시 켜진 뒤 같은 번호를 다른 계정에 합치려는 신호는 받는 쪽이 거절한다 — PostHog는 이미 누군가로
    확인된 번호를 `$identify`로 다른 사람에 합치지 않는다.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._owners: OrderedDict[str, str] = OrderedDict()

    def first(self, number: str, account_id: str) -> bool:
        """이 번호를 합치는 것이 처음인가. 이미 어느 계정에든 합쳤으면 거짓이다."""
        with self._lock:
            if number in self._owners:
                return False
            self._owners[number] = account_id
            if len(self._owners) > CLAIM_LIMIT:
                self._owners.popitem(last=False)
        return True

    def taken(self, number: str) -> bool:
        with self._lock:
            return number in self._owners


_claims = Claims()


def claim(number: str, account_id: str) -> bool:
    """이 번호를 이 계정에 합쳐도 되는가. 합치는 번호는 다른 브라우저에 다시 주지 않는다."""
    _newcomers.forget(number)
    return _claims.first(number, account_id)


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
    refuses = refuses_tracking(request)
    if account := _account(peek_access_token(request)):
        return Visitor(
            account_id=account,
            device_id=tool,
            session_id=session,
            source=VisitorSource.ACCOUNT,
            # 계정 번호가 남아 있으면 합치지 않는다. 다른 계정이면 두 사람이 하나가 된다.
            earlier_id="" if cookie_is_account or refuses else cookie,
        )
    if account := _account(peek_refresh_token(request), refresh=True):
        return Visitor(device_id=account, session_id=session, source=VisitorSource.ACCOUNT)
    if tool:
        return Visitor(device_id=tool, session_id=session, source=VisitorSource.BROWSER_TOOL)
    if refuses:
        return Visitor()
    # 계정에 합친 번호를 로그인하지 않은 다른 브라우저가 들고 있으면 새 번호를 준다.
    if cookie and (cookie_is_account or not _claims.taken(cookie)):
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
    number, is_account = extract_visitor(request)
    if signed_in:
        # 갱신 토큰만으로 안 계정은 아직 합치지 않았다. 지금 덮으면 로그인 전의 행동을 잃는다.
        if (
            is_account
            and number == visitor.id
            or number
            and not is_account
            and not visitor.account_id
        ):
            return
        planted = visitor.id
    elif visitor.source is VisitorSource.COOKIE:
        # 쿠키에서 온 번호면 다시 심지 않는다. 계정 번호라는 표시를 지우면 다음 계정에 합쳐진다.
        planted = "" if number == visitor.id else visitor.id
    elif visitor.source is VisitorSource.NETWORK:
        planted = _newcomers.next_number(visitor.id)
    else:
        return
    # 여럿이 나누어 쓰는 저장소에 담기는 응답에 심으면 한 사람의 번호가 다른 사람에게 간다.
    shared = "public" in str(response.headers.get("cache-control") or "")
    if not planted or refuses_tracking(request) or shared or sets_visitor(response):
        return
    attach_visitor(
        response,
        planted,
        is_account=signed_in,
        cross_site=get_settings().oauth_cookie_cross_site,
    )
