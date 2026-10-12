"""`JwtCodec`의 서명·검증 계약 테스트."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from src.core.ports.token_codec import TokenClaims, TokenExpired, TokenInvalid, TokenKind
from src.infra.auth.jwt_codec import JwtCodec

SECRET = "test-secret-key-that-is-long-enough-for-hs256"
CLAIMS = TokenClaims(account_id="acc-1", session_id="sess-1", kind=TokenKind.ACCESS)


def _future() -> datetime:
    return datetime.now(UTC) + timedelta(minutes=5)


def _raw(payload: dict[str, object], *, secret: str = SECRET, algorithm: str = "HS256") -> str:
    return jwt.encode(payload, secret, algorithm=algorithm)


def test_round_trip_preserves_both_claims() -> None:
    codec = JwtCodec(SECRET)
    assert codec.verify(codec.sign(CLAIMS, expires_at=_future())) == CLAIMS


def test_expired_token_raises_token_expired() -> None:
    codec = JwtCodec(SECRET)
    token = codec.sign(CLAIMS, expires_at=datetime.now(UTC) - timedelta(seconds=10))
    with pytest.raises(TokenExpired):
        codec.verify(token)


def test_expired_is_not_reported_as_invalid() -> None:
    codec = JwtCodec(SECRET)
    token = codec.sign(CLAIMS, expires_at=datetime.now(UTC) - timedelta(seconds=10))
    with pytest.raises(Exception) as info:
        codec.verify(token)
    assert not isinstance(info.value, TokenInvalid)


def test_tampered_signature_raises_token_invalid() -> None:
    codec = JwtCodec(SECRET)
    token = codec.sign(CLAIMS, expires_at=_future())
    head, payload, sig = token.split(".")
    flipped = ("A" if sig[0] != "A" else "B") + sig[1:]
    with pytest.raises(TokenInvalid):
        codec.verify(".".join([head, payload, flipped]))


def test_different_secret_raises_token_invalid() -> None:
    token = JwtCodec("another-secret-key-that-is-long-enough-xx").sign(CLAIMS, expires_at=_future())
    with pytest.raises(TokenInvalid):
        JwtCodec(SECRET).verify(token)


@pytest.mark.parametrize("garbage", ["", "not-a-jwt", "a.b.c", "....."])
def test_garbage_raises_token_invalid(garbage: str) -> None:
    with pytest.raises(TokenInvalid):
        JwtCodec(SECRET).verify(garbage)


@pytest.mark.parametrize("missing", ["account_id", "session_id", "exp"])
def test_missing_required_claim_raises_token_invalid(missing: str) -> None:
    payload: dict[str, object] = {
        "account_id": "acc-1",
        "session_id": "sess-1",
        "kind": "access",
        "exp": _future(),
    }
    del payload[missing]
    with pytest.raises(TokenInvalid):
        JwtCodec(SECRET).verify(_raw(payload))


def test_non_string_claim_raises_token_invalid() -> None:
    token = _raw({"account_id": 1, "session_id": "sess-1", "exp": _future()})
    with pytest.raises(TokenInvalid):
        JwtCodec(SECRET).verify(token)


def test_token_signed_with_different_algorithm_is_rejected() -> None:
    payload = {"account_id": "acc-1", "session_id": "sess-1", "kind": "access", "exp": _future()}
    token = _raw(payload, algorithm="HS512")
    with pytest.raises(TokenInvalid):
        JwtCodec(SECRET, "HS256").verify(token)


def test_unsigned_none_algorithm_token_is_rejected() -> None:
    payload = {"account_id": "acc-1", "session_id": "sess-1", "kind": "access", "exp": _future()}
    token = jwt.encode(payload, None, algorithm="none")
    with pytest.raises(TokenInvalid):
        JwtCodec(SECRET).verify(token)


def test_exp_claim_matches_expires_at_to_the_second() -> None:
    expires_at = datetime(2030, 1, 1, 12, 0, 0, tzinfo=UTC)
    token = JwtCodec(SECRET).sign(CLAIMS, expires_at=expires_at)
    decoded = jwt.decode(token, SECRET, algorithms=["HS256"], options={"verify_exp": False})
    assert decoded["exp"] == int(expires_at.timestamp())


def test_payload_contains_only_identifiers_kind_and_exp() -> None:
    token = JwtCodec(SECRET).sign(CLAIMS, expires_at=_future())
    decoded = jwt.decode(token, SECRET, algorithms=["HS256"])
    assert set(decoded) == {"account_id", "session_id", "kind", "exp"}


# ---------------------------------------------------------------------------
# 토큰 종류
# ---------------------------------------------------------------------------
def test_the_kind_survives_a_round_trip() -> None:
    codec = JwtCodec(SECRET)
    refresh = TokenClaims(account_id="acc-1", session_id="sess-1", kind=TokenKind.REFRESH)

    assert codec.verify(codec.sign(refresh, expires_at=_future())).kind is TokenKind.REFRESH


def test_a_token_without_a_kind_is_refused() -> None:
    """종류를 싣지 않은 토큰을 Access로 가정하면 종류를 가른 의미가 사라진다 — 옛 토큰이
    그대로 통하면 그 틈으로 Refresh가 헤더에 실린다."""
    with pytest.raises(TokenInvalid):
        JwtCodec(SECRET).verify(_raw({"account_id": "a", "session_id": "s", "exp": _future()}))


def test_an_unknown_kind_is_refused() -> None:
    with pytest.raises(TokenInvalid):
        JwtCodec(SECRET).verify(
            _raw({"account_id": "a", "session_id": "s", "kind": "admin", "exp": _future()})
        )


@pytest.mark.parametrize("kind", [None, 1, [], {}])
def test_non_string_token_kind_is_refused(kind) -> None:
    with pytest.raises(TokenInvalid):
        JwtCodec(SECRET).verify(
            _raw({"account_id": "a", "session_id": "s", "kind": kind, "exp": _future()})
        )
