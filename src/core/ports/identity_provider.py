"""외부 제공자에게 "이 로그인이 진짜인지" 묻는 Port.

역할/범위: 도메인은 이 계약만 알고, 어느 제공자인지도 어떤 방식으로 검증하는지도 모른다.
구현은 `src/infra/`에 제공자별로 둔다.

## 계약을 좁게 둔 이유

제공자가 주는 정보는 많지만 우리는 **외부 식별자와 이메일**만 받는다. 더 받으면 보관과 삭제
책임이 늘고, 자격 판정에 쓰이지도 않는다. 프로필에 필요한 값은 사용자가 직접 입력한다.

제공자가 준 토큰이나 갱신 수단을 돌려받지 않는다 — 우리가 그것을 들고 있을 이유가 없다.
"""

from typing import Protocol

from src.core.types.account.enums import IdentityProvider
from src.core.types.account.models import ProviderIdentity


class IdentityProviderPort(Protocol):
    """제공자가 발급한 증명을 검증해 신원으로 바꾼다.

    `provider`는 이 구현이 어느 제공자를 담당하는지를 밝힌다 — 조립 지점이 제공자별 구현을
    고르는 데 쓰고, 도메인은 요청에 실린 제공자 이름으로 그 중 하나를 선택한다.

    검증이 실패하면 예외를 던진다. `None`을 돌려주지 않는 이유: 호출부가 그것을 "검증 통과했지만
    정보가 없음"으로 오해할 수 있다.
    """

    @property
    def provider(self) -> IdentityProvider: ...

    async def verify(self, credential: str) -> ProviderIdentity: ...
