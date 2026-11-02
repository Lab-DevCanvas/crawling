"""계정별 저장 목록·채팅 저장 계약. 저장 기술과 HTTP를 모른다."""

from typing import Protocol


class WorkspaceRepositoryPort(Protocol):
    async def read(self, account_id: str) -> dict: ...

    async def replace(self, account_id: str, revision: int, data: dict) -> bool: ...

    async def close(self, account_id: str) -> None: ...
