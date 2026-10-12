"""
외부 제공자가 발급한 ID 토큰을 검증하는 어댑터.

역할/범위: 제공자의 공개 키를 받아 서명을 확인하고, 발급자와 대상이 우리 것인지 보고, 변하지
않는 외부 식별자와 이메일만 돌려준다. 계정을 만들거나 역할을 정하는 일은 도메인의 몫이고 이
파일은 그것을 모른다.

## 제공자별로 클래스를 따로 두지 않은 이유

Google과 Apple은 둘 다 같은 규격(OIDC)의 ID 토큰을 주고, **다른 것은 발급자·대상·키 주소라는
설정값 셋뿐**이다. 클래스를 둘로 나누면 서명 검증과 발급자 확인 같은 **보안 로직이 두 벌이
되고**, 한쪽만 고쳐지는 순간 그 제공자 경로의 검사가 약해진다. 그 차이를 알아챌 방법도 없다.
그래서 검증은 한 곳에 두고 제공자별 차이는 조립 지점에서 값으로 준다.

## 틀리면 무엇이 일어나는가

| 빠뜨리면 | 결과 |
|---|---|
| 알고리즘 고정 | 토큰 머리글이 말하는 방식을 그대로 믿게 된다 — 서명 없는 토큰이나,
  공개 키를 비밀 키로 쓰는 위조가 통과한다 |
| 대상(`aud`) 확인 | **다른 앱용으로 발급된 토큰이 우리 계정에 로그인된다.** 그 토큰은
  제공자가 정상 발급한 것이라 서명도 맞다 |
| 발급자(`iss`) 확인 | 우리가 믿지 않는 곳이 발급한 토큰이 통과한다 |
| 키 회전 대응 | 제공자가 키를 바꾸는 순간 모든 로그인이 실패한다 |

## 키를 캐시하되 모르는 키에 다시 받는다

제공자는 키를 주기적으로 바꾼다. 매 검증마다 키를 받으면 로그인마다 외부 호출이 하나 늘고,
한 번만 받아 두면 회전 시점에 전부 실패한다. 그래서 캐시하고, **처음 보는 키 식별자가 오면 한
번 다시 받는다** — 회전은 그 지점에서 저절로 흡수된다.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import httpx
import jwt

from src.core.types.account.enums import IdentityProvider
from src.core.types.account.models import ProviderIdentity
from src.shared.errors.base import UnauthenticatedError

#: 받아들이는 서명 방식. 제공자가 쓰는 것만 둔다.
#:
#: 목록으로 고정하는 이유는 모듈 docstring의 표에 있다 — 토큰이 스스로 말하는 방식을 믿으면
#: 검증이 통째로 무력해진다.
_ALLOWED_ALGORITHMS: tuple[str, ...] = ("RS256",)

#: 공개 키를 다시 받기 전 최소 간격(초).
#:
#: 모르는 키가 올 때마다 바로 받으면, 잘못된 토큰을 반복해 보내 외부 호출을 유발할 수 있다.
_REFETCH_INTERVAL_SECONDS = 60.0


class IdentityVerificationFailed(UnauthenticatedError):
    """제공자 증명을 신뢰할 수 없다.

    이유를 메시지에 자세히 담지 않는다 — 어느 검사에서 걸렸는지 알려주면 어디를 고쳐야 통과하는지
    알려주는 것과 같다. 추적은 로그가 아니라 원인별 예외 없이 상태코드로 한다.
    """


@dataclass
class ProviderConfig:
    """제공자 하나를 검증하는 데 필요한 값.

    전부 조립 지점에서 온다 — 이 파일은 설정을 읽지 않는다. 주소를 코드에 두지 않는 이유는 AI
    공급자에서 이미 겪었다(설정을 갈아도 기본값을 쓰는 경로가 남는다).
    """

    provider: IdentityProvider
    #: 믿을 발급자. Google은 두 가지 표기를 쓰므로 목록으로 받는다.
    issuers: tuple[str, ...]
    #: 우리 앱 식별자. 이것이 비면 대상 확인이 사라지므로 조립 시점에 막는다.
    audience: str
    jwks_url: str


@dataclass
class _KeyCache:
    """키 식별자 → 공개 키."""

    keys: dict[str, object] = field(default_factory=dict)
    #: 마지막으로 받은 시각. `None`은 "아직 한 번도 받지 않았다"다 — 0으로 두면 그 값이 간격
    #: 계산에 섞여 **첫 조회까지 막힌다**(실제로 그렇게 막혔다).
    fetched_at: float | None = None


class OidcIdentityProvider:
    """제공자 ID 토큰을 검증해 신원으로 바꾼다."""

    def __init__(
        self,
        config: ProviderConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 5.0,
        monotonic: object = None,
    ) -> None:
        if not config.audience:
            # 대상이 비면 모든 앱의 토큰이 통과한다. 호출 시점에 조용히 넘어가지 않게 여기서 막는다.
            raise ValueError(f"{config.provider} 대상(audience)이 설정되지 않았다")
        if not config.issuers:
            raise ValueError(f"{config.provider} 발급자가 설정되지 않았다")
        self._config = config
        self._transport = transport
        self._timeout = timeout
        # 시간 공급자를 주입받는다 — 재받기 간격을 테스트로 고정할 수 있어야 한다.
        self._monotonic = monotonic if callable(monotonic) else time.monotonic
        self._cache = _KeyCache()

    @property
    def provider(self) -> IdentityProvider:
        return self._config.provider

    async def verify(self, credential: str) -> ProviderIdentity:
        """ID 토큰을 검증하고 외부 식별자·이메일을 돌려준다."""
        key_id = self._key_id(credential)
        key = await self._public_key(key_id)
        payload = self._decode(credential, key)
        return self._identity(payload)

    def _key_id(self, credential: str) -> str:
        """어느 키로 서명됐는지. 서명을 확인하기 **전에** 읽는 유일한 값이다.

        머리글은 아직 검증되지 않은 데이터이므로 여기서는 키를 고르는 데만 쓰고, 그 밖의 어떤
        판단에도 쓰지 않는다.
        """
        try:
            header = jwt.get_unverified_header(credential)
        except jwt.PyJWTError:
            raise IdentityVerificationFailed("제공자 증명을 신뢰할 수 없습니다.") from None
        key_id = header.get("kid")
        if not isinstance(key_id, str) or not key_id:
            raise IdentityVerificationFailed("제공자 증명을 신뢰할 수 없습니다.")
        return key_id

    async def _public_key(self, key_id: str) -> object:
        cached = self._cache.keys.get(key_id)
        if cached is not None:
            return cached

        last = self._cache.fetched_at
        if last is not None and self._monotonic() - last < _REFETCH_INTERVAL_SECONDS:
            # 방금 받았는데도 없는 키다 — 회전이 아니라 잘못된 토큰일 가능성이 높다.
            raise IdentityVerificationFailed("제공자 증명을 신뢰할 수 없습니다.")

        await self._fetch_keys()
        refreshed = self._cache.keys.get(key_id)
        if refreshed is None:
            raise IdentityVerificationFailed("제공자 증명을 신뢰할 수 없습니다.")
        return refreshed

    async def _fetch_keys(self) -> None:
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport
            ) as client:
                response = await client.get(self._config.jwks_url)
                response.raise_for_status()
                document = response.json()
        except (httpx.HTTPError, ValueError):
            # 키를 못 받으면 검증할 수 없다. 캐시에 있던 키는 그대로 남겨 둔다 — 일시적인 장애에
            # 이미 알던 키까지 버리면 멀쩡한 로그인이 함께 끊긴다.
            raise IdentityVerificationFailed("제공자 증명을 확인할 수 없습니다.") from None

        entries = document.get("keys") if isinstance(document, dict) else None
        if not isinstance(entries, list):
            raise IdentityVerificationFailed("제공자 증명을 확인할 수 없습니다.")

        keys: dict[str, object] = {}
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            key_id = entry.get("kid")
            if not isinstance(key_id, str) or not key_id:
                continue
            try:
                keys[key_id] = jwt.PyJWK.from_dict(entry).key
            except (jwt.PyJWTError, KeyError, ValueError):
                # 읽을 수 없는 항목 하나가 나머지 키를 못 쓰게 만들어서는 안 된다.
                continue

        if not keys:
            raise IdentityVerificationFailed("제공자 증명을 확인할 수 없습니다.")

        # 알던 키에 **더한다.** 갈아치우면 회전 중에 제공자가 새 키만 내보내는 순간 아직 유효한
        # 옛 키로 서명된 토큰이 전부 거부되고, 다시 받기 간격 때문에 그 상태가 한동안 유지된다.
        merged = dict(self._cache.keys)
        merged.update(keys)
        self._cache = _KeyCache(keys=merged, fetched_at=self._monotonic())

    def _decode(self, credential: str, key: object) -> dict[str, object]:
        try:
            payload = jwt.decode(
                credential,
                key=key,  # type: ignore[arg-type]
                algorithms=list(_ALLOWED_ALGORITHMS),
                audience=self._config.audience,
                issuer=list(self._config.issuers),
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except jwt.PyJWTError:
            raise IdentityVerificationFailed("제공자 증명을 신뢰할 수 없습니다.") from None
        if not isinstance(payload, dict):
            raise IdentityVerificationFailed("제공자 증명을 신뢰할 수 없습니다.")
        return payload

    def _identity(self, payload: dict[str, object]) -> ProviderIdentity:
        subject = payload.get("sub")
        if not isinstance(subject, str) or not subject:
            raise IdentityVerificationFailed("제공자 증명을 신뢰할 수 없습니다.")

        return ProviderIdentity(
            provider=self._config.provider,
            subject=subject,
            email=_verified_email(payload),
        )


def _verified_email(payload: dict[str, object]) -> str | None:
    """확인된 이메일만 돌려준다.

    확인되지 않은 주소를 그대로 받지 않는 이유: 첫 운영자 지정이 이메일로 이뤄지므로, 확인되지
    않은 주소를 믿으면 그 주소를 적어 넣은 사람이 운영자가 될 수 있다.

    제공자가 이 값을 문자열 `"true"`로 주는 경우가 있어 둘 다 참으로 본다 — 한쪽만 보면 그
    제공자에서는 확인된 이메일이 전부 버려진다.
    """
    email = payload.get("email")
    if not isinstance(email, str) or not email:
        return None

    verified = payload.get("email_verified")
    if verified is True or (isinstance(verified, str) and verified.lower() == "true"):
        return email
    return None
