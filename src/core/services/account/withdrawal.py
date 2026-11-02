"""탈퇴 시 개인 데이터와 모든 세션을 제거한다. 실패는 호출자에게 전파한다."""

from src.core.ports.account_repository import AccountRepositoryPort
from src.core.ports.session_store import SessionStorePort
from src.core.ports.workspace_repository import WorkspaceRepositoryPort


class WithdrawalService:
    def __init__(
        self,
        accounts: AccountRepositoryPort,
        workspaces: WorkspaceRepositoryPort,
        sessions: SessionStorePort,
    ) -> None:
        self._accounts = accounts
        self._workspaces = workspaces
        self._sessions = sessions

    async def withdraw(self, account_id: str) -> None:
        await self._workspaces.close(account_id)
        await self._accounts.delete_account(account_id)
        await self._sessions.revoke_all(account_id)
