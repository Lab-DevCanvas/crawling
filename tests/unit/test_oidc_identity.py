"""제공자 ID 토큰 검증 테스트 — 실제 키 쌍으로 위조 시나리오를 돌린다.

이 검증이 틀리면 **누구나 로그인할 수 있게 된다.** 그리고 틀렸다는 것이 드러나지 않는다 —
정상 로그인은 그대로 되기 때문이다. 그래서 통과 경로 하나보다 거절 경로 여럿이 중요하다.

실제 제공자를 부르지 않는다. 키 쌍을 테스트 안에서 만들고, 키 목록 응답은 전송을 바꿔 끼워
돌려준다 — 그래야 "대상이 다른 토큰"이나 "다른 키로 서명한 토큰"처럼 제공자가 만들어 주지 않는
상황을 만들 수 있다.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from src.core.types.account.enums import IdentityProvider
from src.infra.auth.oidc_identity import (
    IdentityVerificationFailed,
    OidcIdentityProvider,
    ProviderConfig,
)

_ISSUER = "https://provider.example.test"
_AUDIENCE = "our-app-client-id"
_JWKS_URL = "https://provider.example.test/keys"


def _key_pair(kid: str) -> tuple[Any, dict[str, Any]]:
    """서명용 비밀 키와, 제공자가 공개할 공개 키 항목."""
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key()))
    public_jwk["kid"] = kid
    public_jwk["alg"] = "RS256"
    public_jwk["use"] = "sig"
    return private, public_jwk


def _token(
    private: Any,
    *,
    kid: str,
    subject: str = "provider-subject-1",
    audience: str = _AUDIENCE,
    issuer: str = _ISSUER,
    email: str | None = "user@example.com",
    email_verified: Any = True,
    expires_in: timedelta = timedelta(minutes=5),
    algorithm: str = "RS256",
    omit: tuple[str, ...] = (),
) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "iss": issuer,
        "aud": audience,
        "sub": subject,
        "exp": int((now + expires_in).timestamp()),
        "iat": int(now.timestamp()),
    }
    if email is not None:
        payload["email"] = email
        payload["email_verified"] = email_verified
    for name in omit:
        payload.pop(name, None)
    return jwt.encode(payload, private, algorithm=algorithm, headers={"kid": kid})


def _jwks_transport(*entries: dict[str, Any], calls: list[str] | None = None):
    def handle(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(str(request.url))
        return httpx.Response(200, json={"keys": list(entries)})

    return httpx.MockTransport(handle)


def _provider(transport: httpx.AsyncBaseTransport, **overrides: Any) -> OidcIdentityProvider:
    config = ProviderConfig(
        provider=overrides.pop("provider", IdentityProvider.GOOGLE),
        issuers=overrides.pop("issuers", (_ISSUER,)),
        audience=overrides.pop("audience", _AUDIENCE),
        jwks_url=overrides.pop("jwks_url", _JWKS_URL),
    )
    return OidcIdentityProvider(config, transport=transport, **overrides)


# ---------------------------------------------------------------------------
# 통과 경로
# ---------------------------------------------------------------------------
def test_a_valid_token_yields_the_subject_and_email():
    private, public = _key_pair("key-1")
    provider = _provider(_jwks_transport(public))

    identity = asyncio.run(provider.verify(_token(private, kid="key-1")))

    assert identity.provider is IdentityProvider.GOOGLE
    assert identity.subject == "provider-subject-1"
    assert identity.email == "user@example.com"


def test_several_issuer_spellings_are_accepted():
    """같은 제공자가 두 가지 발급자 표기를 쓰는 경우가 있다 — 한쪽만 받으면 절반이 실패한다."""
    private, public = _key_pair("key-1")
    provider = _provider(_jwks_transport(public), issuers=("https://other.example.test", _ISSUER))

    identity = asyncio.run(provider.verify(_token(private, kid="key-1")))

    assert identity.subject == "provider-subject-1"


# ---------------------------------------------------------------------------
# 거절 경로 — 여기가 이 테스트의 본체다
# ---------------------------------------------------------------------------
def test_a_token_for_another_audience_is_refused():
    """제공자가 정상 발급했고 서명도 맞는 토큰이다. 대상을 안 보면 그것으로 로그인된다."""
    private, public = _key_pair("key-1")
    provider = _provider(_jwks_transport(public))

    with pytest.raises(IdentityVerificationFailed):
        asyncio.run(provider.verify(_token(private, kid="key-1", audience="someone-elses-app")))


def test_a_token_from_another_issuer_is_refused():
    private, public = _key_pair("key-1")
    provider = _provider(_jwks_transport(public))

    with pytest.raises(IdentityVerificationFailed):
        asyncio.run(
            provider.verify(_token(private, kid="key-1", issuer="https://evil.example.test"))
        )


def test_a_token_signed_with_an_unrelated_key_is_refused():
    """공개된 키 목록에 없는 키로 서명한 토큰 — 위조의 기본형이다."""
    _, public = _key_pair("key-1")
    attacker_private, _ = _key_pair("key-1")
    provider = _provider(_jwks_transport(public))

    with pytest.raises(IdentityVerificationFailed):
        asyncio.run(provider.verify(_token(attacker_private, kid="key-1")))


def test_an_expired_token_is_refused():
    private, public = _key_pair("key-1")
    provider = _provider(_jwks_transport(public))

    with pytest.raises(IdentityVerificationFailed):
        asyncio.run(provider.verify(_token(private, kid="key-1", expires_in=timedelta(minutes=-1))))


def test_a_token_without_a_key_identifier_is_refused():
    """키를 고를 수 없으면 검증할 수 없다. 아무 키로나 시도해서는 안 된다."""
    private, public = _key_pair("key-1")
    provider = _provider(_jwks_transport(public))
    token = jwt.encode(
        {
            "iss": _ISSUER,
            "aud": _AUDIENCE,
            "sub": "s",
            "exp": int((datetime.now(UTC) + timedelta(minutes=5)).timestamp()),
        },
        private,
        algorithm="RS256",
    )

    with pytest.raises(IdentityVerificationFailed):
        asyncio.run(provider.verify(token))


def test_an_unsigned_token_is_refused():
    """서명 방식을 고정하지 않으면 서명 없는 토큰이 통과한다."""
    _, public = _key_pair("key-1")
    provider = _provider(_jwks_transport(public))
    token = jwt.encode(
        {
            "iss": _ISSUER,
            "aud": _AUDIENCE,
            "sub": "s",
            "exp": int((datetime.now(UTC) + timedelta(minutes=5)).timestamp()),
        },
        key="",
        algorithm="none",
        headers={"kid": "key-1"},
    )

    with pytest.raises(IdentityVerificationFailed):
        asyncio.run(provider.verify(token))


@pytest.mark.parametrize("missing", ["exp", "iss", "aud", "sub"])
def test_a_token_missing_a_required_claim_is_refused(missing: str):
    private, public = _key_pair("key-1")
    provider = _provider(_jwks_transport(public))

    with pytest.raises(IdentityVerificationFailed):
        asyncio.run(provider.verify(_token(private, kid="key-1", omit=(missing,))))


def test_garbage_is_refused():
    _, public = _key_pair("key-1")
    provider = _provider(_jwks_transport(public))

    with pytest.raises(IdentityVerificationFailed):
        asyncio.run(provider.verify("not-a-token"))


# ---------------------------------------------------------------------------
# 이메일 — 첫 운영자 지정이 이 값에 달려 있다
# ---------------------------------------------------------------------------
def test_an_unverified_email_is_dropped():
    """확인되지 않은 주소를 믿으면, 그 주소를 적어 넣은 사람이 운영자가 될 수 있다."""
    private, public = _key_pair("key-1")
    provider = _provider(_jwks_transport(public))

    identity = asyncio.run(provider.verify(_token(private, kid="key-1", email_verified=False)))

    assert identity.email is None
    assert identity.subject == "provider-subject-1"


def test_a_string_true_counts_as_verified():
    """제공자가 이 값을 문자열로 주는 경우가 있다 — 한쪽만 보면 확인된 이메일이 전부 버려진다."""
    private, public = _key_pair("key-1")
    provider = _provider(_jwks_transport(public))

    identity = asyncio.run(provider.verify(_token(private, kid="key-1", email_verified="true")))

    assert identity.email == "user@example.com"


def test_a_token_without_an_email_still_logs_in():
    """제공자가 이메일을 주지 않는 구성이 있다. 그 사람도 로그인은 되어야 한다."""
    private, public = _key_pair("key-1")
    provider = _provider(_jwks_transport(public))

    identity = asyncio.run(provider.verify(_token(private, kid="key-1", email=None)))

    assert identity.email is None


# ---------------------------------------------------------------------------
# 키 회전과 캐시
# ---------------------------------------------------------------------------
def test_keys_are_fetched_once_and_reused():
    """매 로그인마다 키를 받으면 외부 호출이 로그인 수만큼 늘어난다."""
    private, public = _key_pair("key-1")
    calls: list[str] = []
    provider = _provider(_jwks_transport(public, calls=calls))

    asyncio.run(provider.verify(_token(private, kid="key-1")))
    asyncio.run(provider.verify(_token(private, kid="key-1")))

    assert len(calls) == 1


def test_an_unknown_key_triggers_one_refetch():
    """제공자가 키를 바꾸면 처음 보는 식별자가 온다 — 그때 다시 받아야 로그인이 끊기지 않는다."""
    old_private, old_public = _key_pair("key-old")
    new_private, new_public = _key_pair("key-new")
    published: list[dict[str, Any]] = [old_public]
    calls: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, json={"keys": list(published)})

    # 시계를 명시적으로 전진시킨다 — 호출 순서에 의존하는 반복자를 쓰면 구현이 시계를 한 번 더
    # 보는 것만으로 테스트가 깨지고, 그 실패는 회전 동작과 아무 관계가 없다.
    elapsed = [0.0]
    provider = _provider(httpx.MockTransport(handle), monotonic=lambda: elapsed[0])

    asyncio.run(provider.verify(_token(old_private, kid="key-old")))
    published.append(new_public)
    elapsed[0] = 1000.0

    identity = asyncio.run(provider.verify(_token(new_private, kid="key-new")))

    assert identity.subject == "provider-subject-1"
    assert len(calls) == 2


def test_a_repeated_unknown_key_does_not_refetch_immediately():
    """잘못된 토큰을 반복해 보내 외부 호출을 유발할 수 있어서는 안 된다."""
    private, _ = _key_pair("key-1")
    _, published = _key_pair("key-published")
    calls: list[str] = []
    provider = _provider(_jwks_transport(published, calls=calls), monotonic=lambda: 0.0)

    for _ in range(3):
        with pytest.raises(IdentityVerificationFailed):
            asyncio.run(provider.verify(_token(private, kid="key-unknown")))

    assert len(calls) == 1


def test_a_key_list_failure_is_a_verification_failure():
    """키를 못 받으면 검증할 수 없다 — 전송 예외가 그대로 올라가면 호출부가 그것을 처리해야 한다."""
    private, _ = _key_pair("key-1")

    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    provider = _provider(httpx.MockTransport(handle))

    with pytest.raises(IdentityVerificationFailed):
        asyncio.run(provider.verify(_token(private, kid="key-1")))


def test_an_unreadable_key_entry_does_not_break_the_others():
    """목록에 읽을 수 없는 항목 하나가 섞여도 나머지 키로 로그인은 되어야 한다."""
    private, public = _key_pair("key-1")
    broken = {"kid": "key-broken", "kty": "RSA"}
    provider = _provider(_jwks_transport(broken, public))

    identity = asyncio.run(provider.verify(_token(private, kid="key-1")))

    assert identity.subject == "provider-subject-1"


# ---------------------------------------------------------------------------
# 조립 실수
# ---------------------------------------------------------------------------
def test_assembling_without_an_audience_is_refused():
    """대상이 비면 모든 앱의 토큰이 통과한다 — 호출 시점에 조용히 넘어가서는 안 된다."""
    with pytest.raises(ValueError, match="audience"):
        OidcIdentityProvider(
            ProviderConfig(
                provider=IdentityProvider.APPLE,
                issuers=(_ISSUER,),
                audience="",
                jwks_url=_JWKS_URL,
            )
        )


def test_assembling_without_an_issuer_is_refused():
    with pytest.raises(ValueError, match="발급자"):
        OidcIdentityProvider(
            ProviderConfig(
                provider=IdentityProvider.APPLE,
                issuers=(),
                audience=_AUDIENCE,
                jwks_url=_JWKS_URL,
            )
        )


def test_the_provider_name_is_reported_for_assembly():
    """조립 지점이 제공자별 구현을 고르는 데 쓴다."""
    _, public = _key_pair("key-1")

    provider = _provider(_jwks_transport(public), provider=IdentityProvider.APPLE)

    assert provider.provider is IdentityProvider.APPLE


def test_only_the_asymmetric_algorithm_is_accepted():
    """허용 목록을 구조로 고정한다.

    행동으로 고정하지 못하는 이유: 알고리즘 혼동 공격(공개 키를 HMAC 비밀로 써서 서명)은 쓰는
    라이브러리가 **자체적으로** 막는다 — 비대칭 키를 HMAC 비밀로 넘기면 거부한다. 그래서 목록을
    넓혀도 그 공격이 통하지 않아, 넓힌 것을 잡는 테스트를 쓸 수 없다.

    그래도 목록은 좁게 유지한다. 라이브러리의 그 보호는 우리 계약이 아니라 그쪽 구현이고, 우리가
    의존하는 방어를 우리 코드에 두지 않으면 그쪽이 바뀌는 순간 아무도 모른다. 이 테스트는 목록이
    넓어지는 것을 잡는다.
    """
    from src.infra.auth.oidc_identity import _ALLOWED_ALGORITHMS

    assert _ALLOWED_ALGORITHMS == ("RS256",)


# ---------------------------------------------------------------------------
# 제공자가 준 공개 키 문서가 망가진 경우
# ---------------------------------------------------------------------------
def _document_transport(document: Any) -> httpx.MockTransport:
    """공개 키 문서를 그대로 돌려주는 전송 — 망가진 모양을 넣어 보기 위한 통로."""
    return httpx.MockTransport(lambda request: httpx.Response(200, json=document))


@pytest.mark.parametrize(
    "document",
    [
        {},
        {"keys": "not-a-list"},
        {"keys": None},
        [],
        "not-an-object",
    ],
    ids=["no-keys", "keys-is-string", "keys-is-null", "top-level-list", "top-level-string"],
)
def test_a_malformed_key_document_is_a_verification_failure(document: Any):
    """모양이 다른 문서를 받으면 거부한다.

    조용히 빈 목록으로 넘기면 **그 다음 검증이 "모르는 키"로 실패**하는데, 그러면 원인이 제공자
    응답이 아니라 토큰인 것으로 읽힌다. 프록시나 로그인 월이 끼어 엉뚱한 본문을 주는 경우가
    실제로 있다.
    """
    private, public = _key_pair("kid-1")
    provider = _provider(_document_transport(document))

    with pytest.raises(IdentityVerificationFailed):
        asyncio.run(provider.verify(_token(private, kid=public["kid"])))


@pytest.mark.parametrize(
    "entry",
    ["not-a-dict", 42, None, {"kty": "RSA"}, {"kid": ""}, {"kid": 123}],
    ids=["string", "number", "null", "no-kid", "empty-kid", "non-string-kid"],
)
def test_an_entry_without_a_usable_identifier_is_skipped(entry: Any):
    """쓸 수 없는 항목은 건너뛴다 — 하나 때문에 나머지 키를 못 쓰게 되면 안 된다.

    여기서는 그 항목이 유일하므로 결과적으로 쓸 키가 없어 거부된다. 다른 항목이 함께 있을 때
    나머지가 살아남는지는 아래 테스트가 본다.
    """
    private, public = _key_pair("kid-1")
    provider = _provider(_document_transport({"keys": [entry]}))

    with pytest.raises(IdentityVerificationFailed):
        asyncio.run(provider.verify(_token(private, kid=public["kid"])))


def test_a_skipped_entry_does_not_hide_the_usable_one():
    """건너뛰기가 **나머지를 살려 두는지**를 본다 — 제공자가 키를 회전할 때 섞여 들어온다."""
    private, public = _key_pair("kid-1")
    provider = _provider(_document_transport({"keys": ["garbage", {"kid": ""}, public]}))

    identity = asyncio.run(provider.verify(_token(private, kid=public["kid"])))

    assert identity.subject == "provider-subject-1"


def test_a_document_with_no_usable_key_is_a_verification_failure():
    """항목은 있는데 하나도 못 읽은 경우 — "키를 받았다"고 보고 넘어가면 캐시가 빈 채로 굳는다."""
    private, public = _key_pair("kid-1")
    provider = _provider(_document_transport({"keys": [{"kid": "k", "kty": "RSA"}]}))

    with pytest.raises(IdentityVerificationFailed):
        asyncio.run(provider.verify(_token(private, kid=public["kid"])))


def test_a_non_string_subject_is_refused():
    """외부 식별자는 계정을 가리키는 값이다.

    필수 클레임 검사는 `sub`가 **있는지**만 본다 — 숫자로 온 경우는 통과한다. 그것을 그대로
    쓰면 계정 식별이 제공자의 직렬화 방식에 묶이고, 표기가 바뀌는 순간 같은 사람이 새 계정을 받는다.
    """
    private, public = _key_pair("kid-1")
    provider = _provider(_jwks_transport(public))
    token = jwt.encode(
        {
            "iss": _ISSUER,
            "aud": _AUDIENCE,
            "sub": 12345,
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        private,
        algorithm="RS256",
        headers={"kid": public["kid"]},
    )

    with pytest.raises(IdentityVerificationFailed):
        asyncio.run(provider.verify(token))
