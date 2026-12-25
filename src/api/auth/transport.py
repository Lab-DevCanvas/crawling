"""
토큰이 요청의 **어디에 실려 오는가** — 이것을 아는 유일한 자리.

역할/범위: 요청에서 Access 토큰 문자열을 꺼내는 일만 한다. 그 토큰이 유효한지, 누구인지, 무엇을
할 수 있는지는 전혀 모른다. 쿠키를 **심는** 일도 하지 않는다 — 심는 자리는 로그인 경로뿐이고,
그 이름을 여기서 가져다 쓴다.

## 왜 한 자리에 모으는가

이 파일이 하나인 덕에 실어 오는 방식을 바꾸는 일이 **한 곳을 고치는 일**이 됐다. 추출이 라우터마다
흩어져 있었다면 모든 라우터를 고쳐야 했고, **한 곳을 빠뜨리면 그 경로만 옛 방식으로 남는다** — 그
상태는 테스트가 통과하는 동안에도 조용히 유지된다.

## 쿠키를 먼저 본다

`httpOnly` 쿠키를 먼저 보고, 없으면 `Authorization` 헤더를 본다.

다른 출처에 쿠키를 보내려면 `SameSite=None`+`Secure`가 필요하고 그것은 HTTPS를 요구한다. 이
서버에는 이름과 인증서가 붙어 있으므로 **그 조건이 충족된다** — 다만 켜고 끄는 것은 설정이고,
꺼져 있으면 같은 출처에서만 흐른다(`src/api/auth/cookies.py`, `docs/accounts-and-auth.md`).

**쿠키를 먼저 보는 이유**(순서가 반대면 생기는 일): 브라우저는 쿠키를 자동으로 싣는다. 헤더를
먼저 보면 낡은 헤더를 들고 있는 화면이 **새 쿠키를 무시하고 옛 토큰으로 계속 돈다** — 그 화면은
로그아웃돼도 한동안 동작하고, 아무것도 실패하지 않는다.

**쿠키로 옮긴 이유**: `httpOnly` 쿠키는 자바스크립트가 읽지 못한다. 그래서 화면에 끼어든 코드가
토큰을 가져갈 수 없다 — 헤더 방식은 토큰을 자바스크립트가 들고 있어야 하므로 그 길이 열려 있다.

## 헤더도 함께 받는다 — 사람이 아닌 호출자를 위해

브라우저가 아닌 호출자(진단 명령, 서버 간 호출, 시험)는 쿠키 저장고를 갖지 않는다. 그쪽까지
쿠키를 요구하면 **그 호출자들이 전부 막힌다.** 그래서 쿠키를 먼저 보고, 없으면 헤더를 본다.

순서가 쿠키 먼저인 이유: 브라우저는 쿠키를 자동으로 싣는다. 헤더를 먼저 보면, 낡은 헤더를 들고
있는 화면이 **새 쿠키를 무시하고 옛 토큰으로 계속 돈다** — 그 화면은 로그아웃돼도 한동안
동작하고, 아무것도 실패하지 않는다.

## 없는 것과 틀린 것을 가리지 않는다

토큰이 없는 것과 모양이 틀린 것을 같은 실패로 돌려준다. 어느 쪽인지 알려주면 "무엇을 고치면
통과하는지"를 알려주는 것과 같다.
"""

from __future__ import annotations

import hmac

from fastapi import Request

from src.shared.config import get_settings
from src.shared.errors.base import UnauthenticatedError

#: 토큰을 싣는 헤더와 그 접두어. 값이 아니라 **이름**이라 코드가 갖는다(규격이 정한 것이다).
AUTHORIZATION_HEADER = "Authorization"
_BEARER_PREFIX = "Bearer "

#: 토큰을 싣는 쿠키 이름. 심는 자리도 이 이름을 가져다 쓴다 — 양쪽에 적으면 한쪽만 바꾼 날
#: 로그인은 성공하는데 **그 뒤 모든 요청이 인증되지 않는다.**
ACCESS_COOKIE = "taco_access"
REFRESH_COOKIE = "taco_refresh"

#: 로그인 흐름을 시작한 브라우저를 가리키는 표식이 담긴 쿠키.
#:
#: 토큰은 아니지만 **요청에서 꺼내는 일**이라 여기 둔다 — 꺼내는 자리를 하나로 모으는 규칙이
#: 토큰에만 적용되면, 그 옆에 같은 일을 하는 자리가 조용히 생긴다.
STATE_COOKIE = "taco_oauth_state"

#: 방문자를 세는 번호가 담긴 쿠키. 권한과 무관하고 이름·메일이 없다.
VISITOR_COOKIE = "taco_visitor"
#: 로그인한 사람의 번호 앞에 붙는 표시. 로그인 전의 번호와 가려야 두 계정을 합치지 않는다.
VISITOR_ACCOUNT_MARK = "a."


def _from_header(request: Request) -> str:
    raw = request.headers.get(AUTHORIZATION_HEADER, "")
    # 접두어 비교는 대소문자를 무시한다 — 규격은 대소문자를 구분하지 않고, 실제로 `bearer`로
    # 보내는 클라이언트가 있다. 구분하면 그 클라이언트만 전부 401이 된다.
    if not raw.lower().startswith(_BEARER_PREFIX.lower()):
        return ""
    return raw[len(_BEARER_PREFIX) :].strip()


def extract_access_token(request: Request) -> str:
    """요청에서 Access 토큰을 꺼낸다. 없거나 모양이 틀리면 401로 거부한다."""
    token = peek_access_token(request)
    if not token:
        raise UnauthenticatedError("인증이 필요합니다.")
    return token


def extract_refresh_token(request: Request, body_token: str | None) -> str:
    """갱신에 쓸 Refresh 토큰을 꺼낸다.

    쿠키를 먼저 보고, 없으면 **요청 본문에 담긴 값**을 쓴다. 본문을 받는 이유: 브라우저가 아닌
    호출자는 쿠키를 갖지 않는다 — 쿠키만 받으면 그쪽의 갱신 경로가 사라진다.

    없으면 401이다. 갱신은 "지금 누구인가"를 묻는 일이므로, 증명이 없으면 거절한다.
    """
    token = request.cookies.get(REFRESH_COOKIE, "").strip() or (body_token or "").strip()
    if not token:
        raise UnauthenticatedError("인증이 필요합니다.")
    return token


def extract_login_state(request: Request) -> str:
    """로그인 흐름을 시작할 때 심어 둔 표식. 없으면 빈 문자열이다.

    없는 것을 예외로 올리지 않는 이유: 그 판단은 "이 흐름이 우리가 시작한 것인가"이고, 그
    판정은 부르는 쪽이 값을 견주며 한다. 여기서 올리면 **없음과 다름**이 다른 실패가 되어,
    둘 중 하나만 고치면 통과하는 길이 생긴다.
    """
    return request.cookies.get(STATE_COOKIE, "")


def peek_access_token(request: Request) -> str:
    """Access 토큰. 없으면 빈 글자다. **인증에 쓰지 않는다** — 누구의 요청인지 셀 때만 쓴다."""
    return request.cookies.get(ACCESS_COOKIE, "").strip() or _from_header(request)


def peek_refresh_token(request: Request) -> str:
    """쿠키로 온 Refresh 토큰. 없으면 빈 글자다. **인증에 쓰지 않는다.**"""
    return request.cookies.get(REFRESH_COOKIE, "").strip()


def extract_visitor(request: Request) -> tuple[str, bool]:
    """방문자 쿠키의 번호와, 그것이 로그인한 사람의 번호인가. 우리가 준 값이 아니면 빈 글자다."""
    value, _, seal = request.cookies.get(VISITOR_COOKIE, "").strip().rpartition(".")
    expected = visitor_seal(value)
    if not expected or not hmac.compare_digest(seal.encode(), expected.encode()):
        return "", False
    return value.removeprefix(VISITOR_ACCOUNT_MARK), value.startswith(VISITOR_ACCOUNT_MARK)


def visitor_seal(value: str) -> str:
    """우리가 준 번호라는 표시. 없으면 남의 번호를 적어 두 사람을 하나로 합칠 수 있다."""
    secret = get_settings().jwt_secret
    if not secret or not value:
        return ""
    return hmac.new(secret.encode(), f"visitor-cookie:{value}".encode(), "sha256").hexdigest()[:32]
