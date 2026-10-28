"""
토큰을 쿠키에 **심고 지우는** 유일한 자리.

역할/범위: 응답에 토큰 쿠키를 붙이거나 치운다. 토큰을 만들지도, 검증하지도 않는다. 꺼내는 자리는
`transport.py`이고, 쿠키 **이름**은 거기서 가져다 쓴다 — 양쪽에 적으면 한쪽만 바꾼 날 로그인은
성공하는데 **그 뒤 모든 요청이 인증되지 않는다.**

## 왜 한 자리에 모으는가

쿠키는 속성 하나만 틀려도 조용히 실패한다. `Secure` 없이 `SameSite=None`을 주면 브라우저가 **그
쿠키를 저장하지 않는다** — 서버는 성공을 돌려주고, 사용자는 로그인한 것처럼 보이는 화면을 받은 뒤
다음 요청에서 로그아웃된다. 그 실패는 서버 로그에 아무것도 남기지 않는다. 그래서 속성을 정하는
자리를 하나로 두고, 그 조합을 확인으로 고정한다.

## 수명을 토큰에서 가져온다

쿠키 수명을 따로 정하지 않고 **토큰의 만료 시각에서 계산한다.** 따로 두면 숫자가 둘이 되고, 한쪽만
바꾼 날 둘 중 짧은 쪽이 조용히 이긴다 — 쿠키가 먼저 사라지면 멀쩡한 토큰을 들고도 로그아웃되고,
토큰이 먼저 죽으면 쿠키는 남아 **보낼 때마다 401을 받는다.**

## `httpOnly`인 이유

자바스크립트가 읽지 못하게 한다. 화면에 끼어든 코드가 토큰을 가져갈 수 없다 — 헤더 방식은 토큰을
자바스크립트가 들고 있어야 하므로 그 길이 열려 있었다.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import Response

from src.api.auth.transport import ACCESS_COOKIE, REFRESH_COOKIE

#: 쿠키를 보낼 경로. 저장소 전체로 두는 이유: 보호된 경로가 `/accounts`·`/activities` 등 여러
#: 묶음에 흩어져 있어, 좁히면 그중 하나가 쿠키를 받지 못한다.
COOKIE_PATH = "/"


def _max_age(expires_at: datetime) -> int:
    """만료 시각까지 남은 초. 이미 지났으면 0이다.

    음수를 그대로 주지 않는 이유: 음수 수명은 "지금 지워라"로 해석되는데, 발급 경로에서 그 일이
    일어나면 **로그인이 성공하면서 쿠키가 지워진다.** 0으로 깎아 두면 브라우저가 세션 쿠키로
    다루고, 그 상태는 적어도 그 화면에서는 동작한다.
    """
    remaining = int((expires_at.astimezone(UTC) - datetime.now(UTC)).total_seconds())
    return max(remaining, 0)


def attach_tokens(
    response: Response,
    *,
    access_token: str,
    refresh_token: str,
    access_expires_at: datetime,
    refresh_expires_at: datetime,
    cross_site: bool,
) -> None:
    """발급된 토큰을 쿠키로 심는다.

    `cross_site`가 켜지면 `SameSite=None; Secure`로 심는다 — 다른 출처의 화면에 보내려면 그
    조합이 필요하고, 그것은 **HTTPS를 요구한다.** 평문 환경에서 켜면 브라우저가 쿠키를 저장하지
    않으므로, 그 선택은 "이 서버가 HTTPS로 서비스된다"는 선언이다.

    끈 상태에서는 `SameSite=Lax`로 심고 `Secure`를 붙이지 않는다 — 평문으로 도는 로컬에서 그래야
    저장된다.
    """
    same_site: str = "none" if cross_site else "lax"
    for name, token, expires_at in (
        (ACCESS_COOKIE, access_token, access_expires_at),
        (REFRESH_COOKIE, refresh_token, refresh_expires_at),
    ):
        response.set_cookie(
            name,
            token,
            max_age=_max_age(expires_at),
            path=COOKIE_PATH,
            httponly=True,
            # `Secure`를 `cross_site`에 묶는다. 떼어 놓으면 "다른 출처에 보내되 평문"이라는
            # 저장되지 않는 조합을 만들 수 있고, 그 실패는 아무 기록도 남기지 않는다.
            secure=cross_site,
            samesite=same_site,  # type: ignore[arg-type]
        )


def clear_tokens(response: Response, *, cross_site: bool) -> None:
    """토큰 쿠키를 치운다 — 로그아웃이 부른다.

    심을 때와 **같은 속성**으로 지운다. 경로나 `SameSite`가 다르면 브라우저가 다른 쿠키로 보아
    지우지 못하고, 그러면 **로그아웃한 사용자가 계속 인증된 채로 남는다.**
    """
    same_site: str = "none" if cross_site else "lax"
    for name in (ACCESS_COOKIE, REFRESH_COOKIE):
        response.delete_cookie(
            name,
            path=COOKIE_PATH,
            httponly=True,
            secure=cross_site,
            samesite=same_site,  # type: ignore[arg-type]
        )
