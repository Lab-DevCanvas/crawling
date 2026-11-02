"""계정과 프로필을 두는 Port.

역할/범위: 도메인은 "외부 신원으로 계정을 찾거나 만들고, 프로필을 읽고 쓴다"만 알고 어느
저장소인지 모른다. 구현은 `src/infra/`에 둔다.

## 왜 이메일로 찾지 않는가

이메일은 바뀔 수 있고, 제공자가 가린 주소를 줄 수도 있다. 그 경우 이메일로 찾으면 같은 사람이
새 계정을 받는다. 제공자가 주는 변하지 않는 식별자로 찾는다.

## 프로필을 같은 Port에 둔 이유

계정과 프로필은 수명이 달라 **타입은 나눴지만**, 둘을 쓰는 쪽이 같고 한 트랜잭션에서 함께
다뤄야 하는 경우(첫 로그인에 빈 프로필을 만드는 등)가 있다. Port를 나누면 그 경계가 저장소
밖으로 새어 호출부가 트랜잭션을 조립하게 된다.
"""

from datetime import datetime
from typing import Protocol

from src.core.types.account.models import (
    Account,
    ProfileSnapshot,
    ProviderIdentity,
    UserProfile,
)


class AccountRepositoryPort(Protocol):
    """계정·프로필·스냅샷의 저장과 조회."""

    async def find_by_identity(self, identity: ProviderIdentity) -> Account | None: ...

    async def find_by_id(self, account_id: str) -> Account | None:
        """매 요청의 역할 판정이 이것을 쓴다 — 토큰에 역할을 담지 않기 때문이다."""
        ...

    async def create(self, account: Account) -> None: ...

    async def update_email(self, account_id: str, email: str | None) -> None:
        """제공자가 준 이메일을 저장된 값과 맞춘다.

        왜 필요한가: 계정은 변하지 않는 외부 식별자로 찾으므로 이메일이 바뀌어도 로그인은
        계속 성공한다 — 그래서 **저장된 이메일이 조용히 낡는다.** 그 값은 우리가 가진 유일한
        연락 수단이고, 첫 운영자 지정도 이메일로 하므로 낡은 값이 남으면 둘 다 틀어진다.

        제공자가 이메일을 주지 않거나 확인되지 않은 주소면 `None`이 온다. 그때 **지우지 않고
        그대로 둔다** — 이전에 확인된 주소를 확인되지 않은 공백으로 덮으면 가진 정보가 줄어든다.
        """

    async def record_login(self, account_id: str, *, at: datetime) -> None:
        """마지막 로그인 시각을 남긴다. 실패해도 로그인 자체를 막지 않아야 하는 기록이다.

        타입을 `datetime`으로 좁혀 둔다 — 느슨하게 두면 구현이 그것을 더 좁힐 수 없다(Protocol의
        인자 타입은 좁히는 방향으로 바꿀 수 없다). 그 결과 구현마다 런타임 검사를 따로 넣게 되고,
        계약이 말해야 할 것을 구현이 말하게 된다.
        """
        ...

    async def get_profile(self, account_id: str) -> UserProfile | None: ...

    async def save_profile(self, profile: UserProfile) -> None: ...

    async def delete_profile(self, account_id: str) -> bool:
        """프로필만 지운다(계정은 남는다). 지울 것이 없었으면 거짓을 돌려준다.

        계정과 따로 지울 수 있어야 하는 이유: 사용자가 "자격 정보만 지우고 계정은 유지"를
        요구할 수 있고, 그것이 최소수집 원칙에 맞다.
        """
        ...

    async def save_snapshot(self, snapshot: ProfileSnapshot) -> None: ...

    async def get_snapshot(self, snapshot_id: str) -> ProfileSnapshot | None:
        """과거 판정의 근거를 되살릴 때 쓴다."""
        ...

    async def set_nickname(
        self, account_id: str, nickname: str, *, only_if_empty: bool = False
    ) -> str: ...

    async def delete_account(self, account_id: str) -> None: ...
