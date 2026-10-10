"""토큰을 서명하고 검증하는 Port.

역할/범위: 도메인은 "서명된 문자열을 만들고 되돌린다"만 알고, 어떤 서명 방식인지도 어떤
라이브러리인지도 모른다. 구현은 `src/infra/`에 둔다.

## 수명을 도메인이 정한다

만료 시각을 **인자로 받는다** — 구현이 정하게 두면 토큰 수명이 라이브러리 설정에 숨고, 수명이
정책인데도 바꿀 때 구현을 고쳐야 한다. 짧은 Access와 긴 Refresh의 차이는 제품 결정이다.

## 만료를 예외로 구분하는 이유

갱신 흐름이 "만료됐다"와 "위조됐다"를 다르게 다뤄야 한다. 만료는 갱신으로 이어지고 위조는
거부로 이어진다. 둘을 같은 실패로 묶으면 정상적인 만료에도 재로그인을 요구하게 된다.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass
class TokenClaims:
    """토큰이 담는 것.

    계정 식별자와 **세션 식별자**만 담는다. 역할을 담지 않는 이유: 담으면 운영자 권한을 뺏어도
    그 토큰이 만료될 때까지 운영자로 남는다. 역할은 매 요청에 저장소에서 읽는다.
    """

    account_id: str
    session_id: str


class TokenExpired(Exception):
    """수명이 지난 토큰 — 갱신으로 이어진다."""


class TokenInvalid(Exception):
    """서명이 맞지 않거나 구조가 깨진 토큰 — 거부로 이어진다."""


class TokenCodecPort(Protocol):
    """토큰을 만들고 되돌린다."""

    def sign(self, claims: TokenClaims, *, expires_at: datetime) -> str: ...

    def verify(self, token: str) -> TokenClaims:
        """서명과 만료를 확인해 내용을 돌려준다.

        만료면 `TokenExpired`, 그 밖의 실패는 `TokenInvalid`를 던진다.
        """
        ...
