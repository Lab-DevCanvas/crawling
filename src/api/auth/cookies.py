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

from src.api.auth.transport import (
    ACCESS_COOKIE,
    REFRESH_COOKIE,
    STATE_COOKIE,
    VISITOR_ACCOUNT_MARK,
    VISITOR_COOKIE,
    visitor_seal,
)

#: 쿠키를 보낼 경로. 저장소 전체로 두는 이유: 보호된 경로가 `/accounts`·`/activities` 등 여러
#: 묶음에 흩어져 있어, 좁히면 그중 하나가 쿠키를 받지 못한다.
COOKIE_PATH = "/"

#: 그 값의 수명(초). 로그인 한 번에 걸리는 시간이면 충분하다.
#:
#: 짧게 두는 이유: 길게 두면 공격자가 미리 만들어 둔 흐름을 **나중에** 피해자에게 밟게 할
#: 창이 그만큼 길어진다.
STATE_MAX_AGE = 600

#: 방문자 번호의 수명(초). 브라우저가 허락하는 가장 긴 값(400일)이다.
VISITOR_MAX_AGE = 400 * 24 * 60 * 60


def _max_age(expires_at: datetime) -> int | None:
    """만료 시각까지 남은 초. **이미 지났으면 `None`이다.**

    `0`을 돌려주지 않는 이유: 브라우저는 수명 `0`을 "지금 지워라"로 읽는다. 발급 경로에서 그
    값을 주면 **로그인이 성공하면서 그 쿠키가 지워진다** — 사용자는 로그인한 화면을 받은 뒤
    다음 요청에서 로그아웃된다. 전에 이 함수의 주석은 "0이면 세션 쿠키로 다룬다"고 적었는데
    사실이 아니었고, 막겠다고 적은 바로 그 결과를 만들고 있었다.

    `None`이면 수명을 적지 않는다 — 그러면 브라우저가 **세션 쿠키**로 다룬다(그 화면이 닫힐
    때까지 유지). 이미 만료된 토큰을 심는 것은 어차피 정상 경로가 아니므로, 적어도 그 자리에서
    조용히 지워지지는 않게 한다.
    """
    remaining = int((expires_at.astimezone(UTC) - datetime.now(UTC)).total_seconds())
    return remaining if remaining > 0 else None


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


def attach_state(response: Response, state: str, *, cross_site: bool) -> None:
    """로그인 흐름을 시작한 브라우저에 표식을 심는다.

    **왜 필요한가**: 이것이 없으면 콜백은 "이 요청이 우리가 시작한 흐름인가"를 알 수 없다.
    공격자가 자기 계정의 인가 코드를 받아 두고 피해자에게 그 콜백 주소를 밟게 하면, 서버는
    교환에 성공해 **공격자 계정의 세션을 피해자 브라우저에 심는다.** 그 뒤 피해자가 넣는
    정보는 공격자가 읽는 계정에 쌓인다.

    제공자가 돌려주는 흐름은 **다른 사이트에서 오는 최상위 이동**이므로 `SameSite=Lax`로는
    이 쿠키가 실리지 않는다. 그래서 이 쿠키만 `None`으로 둔다 — 토큰 쿠키와 달리 값이 비밀이
    아니고, 비교에만 쓰인다.
    """
    response.set_cookie(
        STATE_COOKIE,
        state,
        max_age=STATE_MAX_AGE,
        path=COOKIE_PATH,
        httponly=True,
        secure=cross_site,
        samesite="none" if cross_site else "lax",
    )


def clear_state(response: Response, *, cross_site: bool) -> None:
    """표식을 치운다 — 한 번 쓰면 끝이다.

    남겨 두면 같은 값으로 **다시 콜백을 밟을 수 있다.**
    """
    response.delete_cookie(
        STATE_COOKIE,
        path=COOKIE_PATH,
        httponly=True,
        secure=cross_site,
        samesite="none" if cross_site else "lax",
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


def attach_visitor(response: Response, number: str, *, is_account: bool, cross_site: bool) -> None:
    """방문자를 세는 번호를 심는다. 토큰이 아니어서 이 값으로는 아무것도 열리지 않는다."""
    value = f"{VISITOR_ACCOUNT_MARK if is_account else ''}{number}"
    if not (seal := visitor_seal(value)):
        return
    response.set_cookie(
        VISITOR_COOKIE,
        f"{value}.{seal}",
        max_age=VISITOR_MAX_AGE,
        path=COOKIE_PATH,
        httponly=True,
        secure=cross_site,
        samesite="none" if cross_site else "lax",
    )


def clear_visitor(response: Response, *, cross_site: bool) -> None:
    """방문자 번호를 치운다 — 탈퇴가 부른다. 로그아웃은 부르지 않는다."""
    response.delete_cookie(
        VISITOR_COOKIE,
        path=COOKIE_PATH,
        httponly=True,
        secure=cross_site,
        samesite="none" if cross_site else "lax",
    )


def sets_visitor(response: Response) -> bool:
    """이 응답이 방문자 번호를 이미 심거나 치우는가."""
    return any(
        value.startswith(f"{VISITOR_COOKIE}=") for value in response.headers.getlist("set-cookie")
    )
