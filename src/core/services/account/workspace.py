"""개인 작업공간 조회와 낙관적 잠금 정책. 프로필은 별도 계정 저장소가 소유한다."""

from src.core.ports.workspace_repository import WorkspaceRepositoryPort
from src.shared.errors.base import ConflictError


class WorkspaceService:
    def __init__(self, repository: WorkspaceRepositoryPort) -> None:
        self._repository = repository

    async def get(self, account_id: str) -> dict:
        return await self._repository.read(account_id)

    async def save(self, account_id: str, revision: int, data: dict) -> dict:
        if not await self._repository.replace(account_id, revision, data):
            raise ConflictError("다른 화면에서 변경됐습니다. 새로 불러온 뒤 다시 저장해주세요.")
        return {"revision": revision + 1, "data": data}
