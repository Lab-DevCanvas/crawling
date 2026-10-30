"""
로그인·갱신·로그아웃의 요청/응답 모델.

역할/범위: HTTP로 주고받는 모양만 정의한다. 토큰을 어떻게 만드는지도, 세션이 얼마나 사는지도
모른다 — 그것은 도메인의 정책이다.

## 제공자가 준 토큰을 `credential`이라 부르는 이유

제공자마다 그것을 다르게 부르고(ID 토큰, 인증 코드), 앞으로 다른 제공자가 붙어도 이름이 맞아야
한다. 필드 이름에 제공자나 방식이 들어가면 그 방식이 바뀔 때 FE까지 함께 고쳐야 한다.

## 응답에 역할을 싣지 않는다

클라이언트가 역할로 화면을 가리는 것은 편의이고, 그 값을 믿어 권한을 정하는 쪽은 서버다. 토큰
발급 응답에 역할을 실으면 그것이 권한의 출처처럼 쓰이기 시작한다 — 역할이 필요하면
`GET /accounts/me`로 그때의 값을 읽는다.
"""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from src.core.types.account.enums import IdentityProvider


class ProviderPath(StrEnum):
    """경로에 쓰는 제공자 이름 — **소문자**다.

    저장되는 어휘(`IdentityProvider`)와 값이 다른 이유: 주소는 소문자가 관례이고, 저장 값은
    대문자 상수로 이미 쓰이고 있다(마이그레이션과 레코드가 그 값을 담고 있어 바꿀 수 없다).

    그래서 목록이 두 벌이 된다 — 제공자를 하나 더할 때 한쪽만 고치면 그 제공자는 경로가 없거나
    경로가 어느 값으로도 변환되지 않는다. 그 어긋남은 `tests/unit/test_auth_api.py`가 두 목록의
    멤버 이름을 맞춰 보며 막는다. 값을 `IdentityProvider`에서 자동으로 만들지 않은 이유: 동적으로
    만든 Enum은 생성되는 클라이언트 타입에서 무엇이 허용되는지 읽히지 않는다.
    """

    GOOGLE = "google"
    APPLE = "apple"

    def to_domain(self) -> IdentityProvider:
        """저장되는 어휘로 바꾼다. 멤버 이름이 같다는 사실에만 의존한다."""
        return IdentityProvider[self.name]


class LoginRequest(BaseModel):
    """제공자가 발급한 증명으로 로그인한다."""

    credential: str = Field(
        min_length=1,
        description="제공자가 발급한 ID 토큰. 서버가 제공자의 공개 키로 직접 검증한다.",
    )
    client_label: str | None = Field(
        default=None,
        max_length=100,
        description=(
            "사용자가 '어느 기기에서 로그인했는지' 보기 위한 설명. 식별이 목적이 아니므로 "
            "정밀하게 받지 않는다."
        ),
    )


class RefreshRequest(BaseModel):
    """Refresh 토큰으로 새 토큰 두 개를 받는다.

    토큰이 **선택**인 이유: 브라우저는 그 값을 쿠키로 보내므로 몸통에 담을 것이 없다. 그래도
    필드를 남기는 이유는 브라우저가 아닌 호출자(진단 명령, 서버 간 호출)가 쿠키 저장고를 갖지
    않기 때문이다 — 없애면 그쪽의 갱신 경로가 사라진다.

    둘 다 없으면 401이다. 어디서 찾는지는 `src/api/auth/transport.py`가 소유한다.
    """

    refresh_token: str | None = Field(default=None, min_length=1)


class TokenPairResponse(BaseModel):
    """발급된 토큰 두 개와 각각의 만료 시각.

    만료 시각을 함께 주는 이유: 클라이언트가 토큰을 열어 보지 않고도 갱신 시점을 정할 수 있다.
    토큰을 열어 보게 하면 그 구조가 클라이언트의 의존 대상이 된다.
    """

    access_token: str
    refresh_token: str
    access_expires_at: datetime
    refresh_expires_at: datetime


class LogoutResponse(BaseModel):
    """끊은 로그인 수. 한 기기만 끊으면 1이고, 전체 로그아웃이면 그 계정의 세션 수다."""

    revoked_sessions: int
