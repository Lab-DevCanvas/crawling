"""
제공자별 상수와, 설정값을 검증기 설정으로 바꾸는 조립 보조.

역할/범위: "Google의 발급자는 무엇인가" 같은 **제공자 고유 사실**만 갖는다. 서명을 어떻게
확인하는지는 `oidc_identity.py`가 하나만 갖고, 어느 값을 쓸지는 설정이 갖는다.

## 발급자를 왜 설정이 아니라 여기에 두는가

발급자는 운영자가 고를 값이 아니라 **그 제공자가 정한 식별자**다. 설정에 두면 환경마다 다른
값이 들어갈 수 있고, 거기에 공격자가 고른 값이 들어가면 발급자 확인이 통째로 무력해진다 —
그 확인은 "우리가 믿지 않는 곳이 발급한 토큰"을 막는 유일한 지점이다.

주소(JWKS)는 반대다. 프록시를 거치거나 막힌 망에서 거울을 쓸 수 있어야 하므로 설정이 갖는다.

## 식별자가 빈 제공자는 목록에서 빠진다

앱 식별자가 없으면 그 제공자의 대상(`aud`) 확인을 할 수 없다. 빈 값으로 검증기를 만들면 모든
앱의 토큰이 통과하므로, **만들지 않고 빼는 쪽**을 고른다 — 그 제공자 로그인만 "알 수 없는
제공자"로 거부되고 나머지는 그대로 동작한다.
"""

from __future__ import annotations

from src.core.types.account.enums import IdentityProvider
from src.infra.auth.oidc_identity import ProviderConfig

#: Google이 ID 토큰의 `iss`에 쓰는 표기. 두 가지를 모두 쓰므로 둘 다 받는다 — 하나만 받으면
#: 다른 표기로 온 정상 토큰이 거부된다.
GOOGLE_ISSUERS: tuple[str, ...] = ("https://accounts.google.com", "accounts.google.com")

#: Apple이 ID 토큰의 `iss`에 쓰는 표기.
APPLE_ISSUERS: tuple[str, ...] = ("https://appleid.apple.com",)


def provider_configs(
    *,
    google_client_id: str,
    google_jwks_url: str,
    apple_client_id: str,
    apple_jwks_url: str,
) -> tuple[ProviderConfig, ...]:
    """채워진 제공자만 검증기 설정으로 바꾼다.

    값을 읽지 않고 받는다 — 설정을 읽는 곳은 조립 지점 하나다.
    """
    configs: list[ProviderConfig] = []
    if google_client_id.strip():
        configs.append(
            ProviderConfig(
                provider=IdentityProvider.GOOGLE,
                issuers=GOOGLE_ISSUERS,
                audience=google_client_id.strip(),
                jwks_url=google_jwks_url,
            )
        )
    if apple_client_id.strip():
        configs.append(
            ProviderConfig(
                provider=IdentityProvider.APPLE,
                issuers=APPLE_ISSUERS,
                audience=apple_client_id.strip(),
                jwks_url=apple_jwks_url,
            )
        )
    return tuple(configs)
