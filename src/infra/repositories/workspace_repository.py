"""user_workspaces 접근 구현. 계정 식별자를 기본키로 쓰며 revision으로 동시 덮어쓰기를 막는다."""

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

from pymongo.database import Database
from pymongo.errors import DuplicateKeyError


class WorkspaceRepository:
    def __init__(self, db: Database) -> None:
        self._collection = db["user_workspaces"]
        # MongoDB의 _id 고유 인덱스가 계정별 한 문서와 조회를 보장한다.

    async def read(self, account_id: str) -> dict:
        row = await asyncio.to_thread(self._collection.find_one, {"_id": account_id})
        if row is None or row.get("deleted"):
            return {"revision": 0, "data": {}}
        return {"revision": row["revision"], "data": row["data"]}

    async def replace(self, account_id: str, revision: int, data: dict) -> bool:
        document = {
            "_id": account_id,
            "revision": revision + 1,
            "data": data,
            "updated_at": datetime.now(ZoneInfo("Asia/Seoul")),
        }
        if revision == 0:
            try:
                await asyncio.to_thread(self._collection.insert_one, document)
                return True
            except DuplicateKeyError:
                return False
        result = await asyncio.to_thread(
            self._collection.replace_one,
            {"_id": account_id, "revision": revision, "deleted": {"$ne": True}},
            document,
        )
        return bool(result.matched_count)

    async def close(self, account_id: str) -> None:
        # 삭제 표식은 진행 중이던 요청이 개인 데이터를 다시 생성하지 못하게 한다.
        await asyncio.to_thread(
            self._collection.replace_one,
            {"_id": account_id},
            {"_id": account_id, "deleted": True},
            upsert=True,
        )
