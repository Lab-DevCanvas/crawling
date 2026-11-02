"""
계정 조회·닉네임 갱신 — 저장소의 없음 처리와 표시 이름 저장을 조율한다.

역할/범위: 추상 Port만 보고, 저장 기술도 HTTP도 모른다. 로그인·세션 발급과 프로필 정책은
도메인(`src/core/services/account/`)이 갖는다 — 그쪽은 제품이 정하는 규칙이고, 이 파일은
"읽어서 없으면 404"라는 표면의 결정만 담는다.

왜 라우터가 Port를 직접 쓰지 않는가: 그러면 "없으면 404"가 라우터에 살게 되고, 같은 계정을 읽는
경로가 둘로 늘 때 그 판단이 한쪽에만 남는다.
"""

from src.core.ports.account_repository import AccountRepositoryPort
from src.core.services.account.nickname import new_nickname
from src.core.types.account.models import Account
from src.shared.errors.account import AccountNotFoundError


class AccountService:
    def __init__(self, accounts: AccountRepositoryPort) -> None:
        self._accounts = accounts

    async def get_account(self, account_id: str) -> Account:
        """세션은 살아 있으나 계정이 지워진 경우를 404로 가른다.

        401로 돌려주지 않는 이유: 인증 자체는 성공했고 다시 로그인해도 같은 결과다. 401로 주면
        클라이언트가 갱신을 한 번 더 시도하고 또 같은 응답을 받는다.
        """
        account = await self._accounts.find_by_id(account_id)
        if account is None:
            raise AccountNotFoundError("계정을 찾을 수 없습니다.")
        if account.nickname is None:
            account.nickname = await self._accounts.set_nickname(
                account_id, new_nickname(), only_if_empty=True
            )
        return account

    async def rename(self, account_id: str, nickname: str) -> Account:
        account = await self.get_account(account_id)
        account.nickname = await self._accounts.set_nickname(account_id, nickname)
        return account
