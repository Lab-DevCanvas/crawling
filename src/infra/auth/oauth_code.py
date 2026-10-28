"""
제공자가 돌려준 **인가 코드를 ID 토큰으로 바꾼다** — 그 교환만 한다.

역할/범위: 브라우저를 상대하는 로그인(코드 흐름)에서, 콜백이 받은 코드를 제공자에게 보내 ID
토큰을 받아 온다. **그 토큰이 진짜인지는 여기서 판단하지 않는다** — 그 일은 이미
`oidc_identity.py`가 한다(서명·대상·발급자·만료). 여기서 또 판단하면 검증이 두 벌이 되고, 한쪽만
고쳐지는 날 **느슨한 쪽으로 로그인이 통과한다.**

## 왜 교환이 필요한가

ID 토큰을 바로 받는 길에서는 이 파일이 쓰이지 않는다. 그 길은 "누군가 이미 ID 토큰을 들고 있다"를
전제하는데, 프런트에 로그인 화면이 없는 동안에는 그 누군가가 없다. 그래서 이 서버가 사용자를
제공자로 보내고(인가 화면), 돌아온 코드를 **비밀값으로** 교환한다.

## 왜 비밀값이 필요한가

교환은 "이 코드를 받은 것이 정말 우리 앱인가"를 묻는다. 그 증명이 클라이언트 비밀값이다. ID
토큰만 받을 때는 교환하지 않으므로 비밀값이 필요 없었다 — 코드 흐름을 열면서 처음 생긴 비밀이다.

## 받은 것을 그대로 믿지 않는다

제공자 응답에 `id_token`이 없으면 **거절한다.** 비어 있는 것을 신원 없음으로 넘기면, 요청한
범위가 바뀌어 제공자가 ID 토큰을 더 이상 주지 않게 된 날 **로그인이 조용히 아무도 아닌 사람을
들여보낸다.**
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

# 검증 실패를 뜻하는 이름은 **검증을 소유한 모듈**이 갖는다 — 여기서 새로 만들면 같은 뜻의
# 이름이 둘이 되고, 부르는 쪽이 둘 다 잡아야 한다.
from src.infra.auth.oidc_identity import IdentityVerificationFailed

#: 교환에 쓰는 제한 시간(초). 오래 매달려 있으면 콜백 응답이 돌아오지 않는다.
TIMEOUT_SECONDS = 5.0

#: 제공자에게 요청하는 범위.
#:
#: `openid`가 **반드시** 있어야 ID 토큰이 온다 — 빼면 교환은 성공하지만 `id_token`이 없고,
#: 그러면 신원을 확인할 수단이 사라진다. `email`은 계정을 사람에게 연결하는 데 쓴다.
SCOPE = "openid email profile"


@dataclass(frozen=True)
class CodeExchangeConfig:
    """코드를 교환하는 데 필요한 값. 전부 설정이 갖는다(배포 환경마다 다르다)."""

    client_id: str
    client_secret: str
    #: 제공자 콘솔에 등록한 값과 **글자까지 같아야** 한다. 다르면 제공자가 교환을 거절한다.
    redirect_uri: str
    authorize_url: str
    token_url: str

    @property
    def usable(self) -> bool:
        """코드 흐름을 켤 수 있는가. 하나라도 비면 그 길만 꺼진다."""
        return all(
            value.strip() for value in (self.client_id, self.client_secret, self.redirect_uri)
        )


def authorization_url(config: CodeExchangeConfig, state: str) -> str:
    """사용자를 보낼 제공자 인가 화면 주소.

    `state`를 함께 보낸다 — 돌아온 요청이 우리가 시작한 것인지 견주는 값이다. 지금 그 대조는
    하지 않지만(별도 결정 사항), 값을 보내지 않으면 나중에 대조를 켤 때 제공자 쪽 설정까지
    다시 건드려야 한다.
    """
    query = httpx.QueryParams(
        {
            "client_id": config.client_id,
            "redirect_uri": config.redirect_uri,
            "response_type": "code",
            "scope": SCOPE,
            "state": state,
            # 교환에서 ID 토큰을 받기 위해 필요하다. 빼면 다시 동의를 묻지 않는 대신
            # 갱신 수단도 오지 않는다 — 지금은 쓰지 않지만 기본값에 맡기지 않고 명시한다.
            "access_type": "online",
        }
    )
    return f"{config.authorize_url}?{query}"


async def exchange_for_id_token(
    config: CodeExchangeConfig,
    code: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    """인가 코드를 ID 토큰으로 바꾼다. 실패하면 **증명이 틀렸다**로 거절한다.

    실패를 한 종류로 돌려주는 이유: 어느 단계에서 틀렸는지 알려주면 "무엇을 고치면 통과하는지"를
    알려주는 것과 같다. 자세한 사유는 호출하는 쪽이 로그에 남긴다.
    """
    try:
        async with httpx.AsyncClient(transport=transport, timeout=TIMEOUT_SECONDS) as client:
            response = await client.post(
                config.token_url,
                data={
                    "code": code,
                    "client_id": config.client_id,
                    "client_secret": config.client_secret,
                    "redirect_uri": config.redirect_uri,
                    "grant_type": "authorization_code",
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
    except httpx.HTTPError as error:
        raise IdentityVerificationFailed("제공자 증명을 신뢰할 수 없습니다.") from error

    if response.status_code != 200:
        raise IdentityVerificationFailed("제공자 증명을 신뢰할 수 없습니다.")

    try:
        payload = response.json()
    except ValueError as error:
        raise IdentityVerificationFailed("제공자 증명을 신뢰할 수 없습니다.") from error

    token = payload.get("id_token") if isinstance(payload, dict) else None
    # 비어 있는 것을 넘기지 않는다 — 넘기면 범위가 바뀐 날 아무도 아닌 사람이 들어온다.
    if not isinstance(token, str) or not token.strip():
        raise IdentityVerificationFailed("제공자 증명을 신뢰할 수 없습니다.")
    return token.strip()


class GoogleAuthorizationCodeExchange:
    """구글의 인가 코드를 ID 토큰으로 바꾸는 구현 — `AuthorizationCodeExchangePort`를 채운다.

    설정을 들고 있을 뿐 상태를 갖지 않는다. 전송을 주입받는 이유: 시험이 제공자 응답을 대역으로
    바꿔 끼울 수 있어야 하고, 그러지 못하면 **이 경로를 실제 호출 없이 확인할 방법이 없다.**
    """

    def __init__(
        self,
        config: CodeExchangeConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._config = config
        self._transport = transport

    @property
    def usable(self) -> bool:
        return self._config.usable

    def authorization_url(self, state: str) -> str:
        return authorization_url(self._config, state)

    async def exchange(self, code: str) -> str:
        return await exchange_for_id_token(self._config, code, transport=self._transport)
