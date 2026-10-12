"""JWT로 `TokenCodecPort`를 구현하는 어댑터.

역할/범위: 계정·세션 식별자를 서명된 JWT 문자열로 바꾸고 되돌리는 일만 한다. 토큰 수명, 비밀키
출처, 역할 판단은 모른다 — 수명은 호출자가 `expires_at`으로, 비밀키와 알고리즘은 조립 지점이
생성자로 넘긴다. 설정을 여기서 읽지 않는다.
"""

from datetime import datetime

import jwt

from src.core.ports.token_codec import TokenClaims, TokenExpired, TokenInvalid, TokenKind

_REQUIRED_CLAIMS = ["exp", "account_id", "session_id", "kind"]


class JwtCodec:
    """`TokenCodecPort`의 JWT 구현."""

    def __init__(self, secret: str, algorithm: str = "HS256") -> None:
        self._secret = secret
        self._algorithm = algorithm

    def sign(self, claims: TokenClaims, *, expires_at: datetime) -> str:
        # 역할 등 다른 값을 싣지 않는다: 토큰에 실리면 권한 회수 후에도 만료까지 남는다.
        payload = {
            "account_id": claims.account_id,
            "session_id": claims.session_id,
            # 종류를 싣지 않으면 Access와 Refresh가 서로 통용된다(TokenKind docstring 참고).
            "kind": claims.kind.value,
            "exp": expires_at,
        }
        return jwt.encode(payload, self._secret, algorithm=self._algorithm)

    def verify(self, token: str) -> TokenClaims:
        try:
            # 알고리즘을 고정한다: 헤더가 주장하는 값을 따르면 공격자가 none이나 약한 방식을 고른다.
            payload = jwt.decode(
                token,
                self._secret,
                algorithms=[self._algorithm],
                options={"require": _REQUIRED_CLAIMS},
            )
        # 만료는 갱신으로, 위조는 거부로 이어지므로 상위 예외보다 먼저 잡아 구분한다.
        except jwt.ExpiredSignatureError as exc:
            raise TokenExpired(str(exc)) from exc
        except jwt.InvalidTokenError as exc:
            raise TokenInvalid(str(exc)) from exc

        account_id = payload.get("account_id")
        session_id = payload.get("session_id")
        # 서명이 맞아도 값이 문자열이 아니면 도메인이 기대한 식별자가 아니므로 KeyError 대신 거부한다.
        if not isinstance(account_id, str) or not isinstance(session_id, str):
            raise TokenInvalid("account_id 또는 session_id가 없거나 문자열이 아니다")
        raw_kind = payload.get("kind")
        if not isinstance(raw_kind, str):
            raise TokenInvalid("kind가 없거나 아는 종류가 아니다")
        try:
            kind = TokenKind(raw_kind)
        except ValueError:
            # 모르는 종류를 Access로 가정하지 않는다 — 가정하면 종류를 가른 의미가 사라진다.
            raise TokenInvalid("kind가 없거나 아는 종류가 아니다") from None
        return TokenClaims(account_id=account_id, session_id=session_id, kind=kind)
