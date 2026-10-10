"""
토큰이 요청의 **어디에 실려 오는가** — 이것을 아는 유일한 자리.

역할/범위: 요청에서 Access 토큰 문자열을 꺼내는 일만 한다. 그 토큰이 유효한지, 누구인지, 무엇을
할 수 있는지는 전혀 모른다.

## 왜 한 자리에 모으는가

지금은 `Authorization` 헤더만 쓴다. 서버에 TLS가 없고 FE와 API가 다른 출처라 크로스사이트
쿠키(`SameSite=None`+`Secure`)를 쓸 수 없기 때문이다(`docs/accounts-and-auth.md`).

그 조건이 풀리면 `httpOnly` 쿠키로 옮기고 싶어진다. 추출이 라우터마다 흩어져 있으면 그때 모든
라우터를 고치게 되고, **한 곳을 빠뜨리면 그 경로만 옛 방식으로 남는다** — 그 상태는 테스트가
통과하는 동안에도 조용히 유지된다. 그래서 바꿀 자리를 하나로 만든다.

## 없는 것과 틀린 것을 가리지 않는다

토큰이 없는 것과 모양이 틀린 것을 같은 실패로 돌려준다. 어느 쪽인지 알려주면 "무엇을 고치면
통과하는지"를 알려주는 것과 같다.
"""

from __future__ import annotations

from fastapi import Request

from src.shared.errors.base import UnauthenticatedError

#: 토큰을 싣는 헤더와 그 접두어. 값이 아니라 **이름**이라 코드가 갖는다(규격이 정한 것이다).
AUTHORIZATION_HEADER = "Authorization"
_BEARER_PREFIX = "Bearer "


def extract_access_token(request: Request) -> str:
    """요청에서 Access 토큰을 꺼낸다. 없거나 모양이 틀리면 401로 거부한다."""
    raw = request.headers.get(AUTHORIZATION_HEADER, "")
    # 접두어 비교는 대소문자를 무시한다 — 규격은 대소문자를 구분하지 않고, 실제로 `bearer`로
    # 보내는 클라이언트가 있다. 구분하면 그 클라이언트만 전부 401이 된다.
    if not raw.lower().startswith(_BEARER_PREFIX.lower()):
        raise UnauthenticatedError("인증이 필요합니다.")
    token = raw[len(_BEARER_PREFIX) :].strip()
    if not token:
        raise UnauthenticatedError("인증이 필요합니다.")
    return token
