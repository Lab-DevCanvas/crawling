"""search_trace_events 접근 구현. 요청·순번 고유키와 TTL로 단계별 기록을 보관한다."""

import asyncio
from collections.abc import Sequence
from dataclasses import asdict
from datetime import datetime, timedelta

from pymongo import UpdateOne
from pymongo.database import Database

from src.core.types.ai_search import SearchTraceEvent


class SearchTraceRepository:
    def __init__(self, db: Database, retention_days: int):
        self.collection = db["search_trace_events"]
        self.retention_days = retention_days
        self.ready = False

    def _append(self, request_id, events, conversation_id, message_id):
        if not self.ready:
            self.collection.create_index("expires_at", expireAfterSeconds=0, name="ttl_trace")
            self.collection.create_index(
                [("request_id", 1), ("sequence", 1)], unique=True, name="trace_sequence"
            )
            self.collection.create_index("message_id", name="trace_message")
            self.ready = True
        writes = []
        for event in events:
            row = asdict(event)
            row.update(
                request_id=request_id,
                conversation_id=conversation_id,
                message_id=message_id,
                expires_at=datetime.fromisoformat(event.at) + timedelta(days=self.retention_days),
            )
            key = {"request_id": request_id, "sequence": event.sequence}
            writes.append(UpdateOne(key, {"$setOnInsert": row}, upsert=True))
        self.collection.bulk_write(writes)

    async def append(
        self,
        request_id: str,
        events: Sequence[SearchTraceEvent],
        *,
        conversation_id: str | None,
        message_id: str | None,
    ) -> None:
        await asyncio.to_thread(self._append, request_id, events, conversation_id, message_id)

    def read(self, *, request_id: str | None = None, message_id: str | None = None) -> list[dict]:
        if not request_id and not message_id:
            raise ValueError("요청 또는 메시지 식별자가 필요합니다.")
        query = {"request_id": request_id} if request_id else {"message_id": message_id}
        return list(
            self.collection.find(query, {"_id": 0})
            .sort([("request_id", 1), ("sequence", 1)])
            .limit(500)
        )
