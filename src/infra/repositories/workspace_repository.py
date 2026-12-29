"""user_workspaces 접근 구현. 계정 식별자를 기본키로 쓰며 revision으로 동시 덮어쓰기를 막는다."""

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

from pymongo.database import Database
from pymongo.errors import DuplicateKeyError


class WorkspaceRepository:
    def __init__(self, db: Database) -> None:
        self._coverage = db["vector_coverage"]
        self._counts = db["recommendation_daily_counts"]
        self._collection = db["user_workspaces"]
        # MongoDB의 _id 고유 인덱스가 계정별 한 문서와 조회를 보장한다.

    async def read(self, account_id: str) -> dict:
        row = await asyncio.to_thread(self._collection.find_one, {"_id": account_id})
        if row is None or row.get("deleted"):
            return {"revision": 0, "data": {}}
        return {"revision": row["revision"], "data": row["data"]}

    async def replace(self, account_id: str, revision: int, data: dict) -> bool:
        previous = await self.history(account_id)
        now = datetime.now(ZoneInfo("Asia/Seoul"))
        fields = {"revision": revision + 1, "data": data, "updated_at": now}
        for ids, times in (("savedIds", "savedAt"), ("applyPlanIds", "plannedAt")):
            before = set(previous.get("data", {}).get(ids, []))
            prior = previous.get(times, {})
            fields[times] = {
                key: prior.get(key, int(now.timestamp() * 1000))
                for key in data.get(ids, [])
                if key not in before or key in prior
            }
        try:
            result = await asyncio.to_thread(
                self._collection.update_one,
                {"_id": account_id, "revision": revision, "deleted": {"$ne": True}},
                {"$set": fields},
                upsert=revision == 0,
            )
            return bool(result.matched_count or result.upserted_id is not None)
        except DuplicateKeyError:
            return False

    async def history(self, account_id: str) -> dict:
        return (
            await asyncio.to_thread(
                self._collection.find_one,
                {"_id": account_id, "deleted": {"$ne": True}},
                {
                    "rows": 1,
                    "fitVersion": 1,
                    "savedAt": 1,
                    "plannedAt": 1,
                    "data.savedIds": 1,
                    "data.applyPlanIds": 1,
                },
            )
            or {}
        )

    async def update_history(self, account_id: str, version: int, rows: list[dict]) -> bool:
        try:
            result = await asyncio.to_thread(
                self._collection.update_one,
                {
                    "_id": account_id,
                    "deleted": {"$ne": True},
                    "fitVersion": version or {"$exists": False},
                },
                {
                    "$set": {"rows": rows, "fitVersion": version + 1},
                    "$setOnInsert": {"revision": 0, "data": {}},
                },
                upsert=version == 0,
            )
            return bool(result.matched_count or result.upserted_id is not None)
        except DuplicateKeyError:
            return False

    async def close(self, account_id: str) -> None:
        # 삭제 표식은 진행 중이던 요청이 개인 데이터를 다시 생성하지 못하게 한다.
        await asyncio.to_thread(
            self._collection.replace_one,
            {"_id": account_id},
            {"_id": account_id, "deleted": True},
            upsert=True,
        )

    async def count(self, day: str, counts: dict) -> None:
        increments = {k: counts[k] for k in ("viewed", "clicked", "saved")}
        base = increments.copy()
        group = counts.get("variant")
        if group:
            increments.update({f"variants.{group}.{k}": v for k, v in base.items()})
        band = counts.get("band")
        if band is not None:
            increments.update({f"bands.{band}.{k}": v for k, v in base.items()})
        await asyncio.to_thread(
            self._counts.update_one, {"_id": day}, {"$inc": increments}, upsert=True
        )

    async def daily_counts(self, days: list[str]) -> dict[str, dict]:
        def read() -> dict[str, dict]:
            return {
                r["_id"]: r
                for r in self._counts.find(
                    {"_id": {"$in": days}},
                    {"viewed": 1, "clicked": 1, "saved": 1, "bands": 1, "variants": 1},
                )
            }

        return await asyncio.to_thread(read)

    async def coverage(self) -> dict | None:
        return await asyncio.to_thread(self._coverage.find_one, {"_id": "latest"}, {"_id": 0})
