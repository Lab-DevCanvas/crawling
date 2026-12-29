"""개인 작업공간 조회와 낙관적 잠금 정책. 프로필은 별도 계정 저장소가 소유한다."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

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

    async def history(self, account_id: str, event: dict | None = None) -> dict:
        """공고별 마지막 행동을 유지한다. 단순 조회는 강한 신호를 덮지 않는다."""
        for _ in range(4):
            state = await self._repository.history(account_id)
            now = int(datetime.now(ZoneInfo("Asia/Seoul")).timestamp() * 1000)
            rows = [r for r in state.get("rows", []) if r["at"] > now - 30 * 86400000]
            if event:
                old = next((r for r in rows if r["id"] == event["id"]), None)
                if not old or event["action"] != "view" or old["action"] == "view":
                    rows = [r for r in rows if r["id"] != event["id"]]
                    if event["action"] != "reset":
                        rows.append({**event, "at": now})
            rows = rows[-100:]
            if rows != state.get("rows", []) and not await self._repository.update_history(
                account_id, state.get("fitVersion", 0), rows
            ):
                continue
            return {
                "rows": rows,
                "savedAt": state.get("savedAt", {}),
                "plannedAt": state.get("plannedAt", {}),
            }
        raise ConflictError("추천 기록이 변경됐습니다. 다시 시도해주세요.")

    async def count(self, counts: dict) -> None:
        if any(counts[key] for key in ("viewed", "clicked", "saved")):
            await self._repository.count(
                datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat(), counts
            )

    async def stats(self) -> list[dict]:
        today = datetime.now(ZoneInfo("Asia/Seoul")).date()
        days = [(today - timedelta(days=i)).isoformat() for i in reversed(range(30))]
        totals = await self._repository.daily_counts(days)
        return [
            {
                "day": day,
                "variants": totals.get(day, {}).get("variants", {}),
                "bands": totals.get(day, {}).get("bands", {}),
                **{key: totals.get(day, {}).get(key, 0) for key in ("viewed", "clicked", "saved")},
            }
            for day in days
        ]

    async def coverage(self) -> dict | None:
        return await self._repository.coverage()
