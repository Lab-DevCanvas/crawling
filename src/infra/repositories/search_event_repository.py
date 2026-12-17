"""MongoDB 변경 outbox. 원장 쓰기와 동일 트랜잭션에서 전역 순번·최신 공고 작업을 저장한다."""

from dataclasses import asdict

from pymongo import ReturnDocument
from pymongo.database import Database

from src.core.types.persistence.search_sync_event import SearchSyncEvent


class SearchEventRepository:
    def __init__(self, db: Database):
        self.collection = db["search_sync_events"]

    def initialize(self) -> None:
        self.collection.create_index("revision", name="idx_search_revision")

    def emit(self, detail_id: str, fingerprint: str, *, session=None) -> None:
        previous = self.collection.find_one({"_id": detail_id}, session=session)
        if previous and previous["fingerprint"] == fingerprint:
            return
        counter = self.collection.find_one_and_update(
            {"_id": "__revision__"},
            {"$inc": {"revision": 1}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
            session=session,
        )
        assert counter is not None
        self.collection.replace_one(
            {"_id": detail_id},
            {
                "_id": detail_id,
                **asdict(SearchSyncEvent(detail_id, fingerprint, counter["revision"])),
            },
            upsert=True,
            session=session,
        )

    def fingerprints(self, detail_ids: list[str]) -> dict[str, str]:
        """공고 ID → 마지막으로 기록한 서명. 기록이 없는 공고는 빠진다."""
        cursor = self.collection.find({"_id": {"$in": detail_ids}}, {"fingerprint": 1})
        return {doc["_id"]: doc["fingerprint"] for doc in cursor}

    def after(self, revision: int, limit: int = 100) -> list[dict]:
        return list(
            self.collection.find({"kind": "event", "revision": {"$gt": revision}}, {"_id": 0})
            .sort("revision", 1)
            .limit(limit)
        )
