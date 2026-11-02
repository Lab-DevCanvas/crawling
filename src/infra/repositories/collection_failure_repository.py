"""
CollectionFailureRepository — `collection_failures` 컬렉션의 유일한 데이터 접근 지점.

역할/범위: 수집 회차에서 저장되지 못한 항목의 기록을 남기고 운영자가 읽는다. 항목을 저장하지 않으므로
이 기록이 없으면 "왜 빠졌는가"가 어디에도 남지 않는다.

보관: `occurred_at`의 TTL 인덱스로 `collection_failure_retention_days`(기본 30일) 뒤에 자동으로 지운다.
같은 항목이 회차마다 실패하면 회차마다 쌓이므로 기간을 두지 않으면 끝없이 는다.
"""

from datetime import UTC, datetime

from pymongo.database import Database

from src.shared.config import get_settings
from src.shared.secret_scrub import scrub


class CollectionFailureRepository:
    def __init__(self, db: Database):
        self._collection = db["collection_failures"]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        days = get_settings().collection_failure_retention_days
        self._collection.create_index(
            "occurred_at", expireAfterSeconds=days * 86400, name="ttl_occurred_at"
        )
        self._collection.create_index([("source", 1), ("occurred_at", -1)], name="idx_source_time")

    def store(self, source: str, failures: list[dict]) -> int:
        """실패 기록을 남기고 건수를 돌려준다. 사유는 저장 직전에 비밀값을 지운다 — 어느 호출부가
        넘겨도 키가 저장소에 남지 않게 하기 위함이다."""
        if not failures:
            return 0
        now = datetime.now(UTC)
        self._collection.insert_many(
            [
                {
                    "source": source,
                    "native_id": failure["native_id"],
                    "kind": failure["kind"],
                    "reason": scrub(failure["reason"]),
                    "occurred_at": now,
                }
                for failure in failures
            ]
        )
        return len(failures)

    def find_recent(self, *, source: str | None, limit: int) -> list[dict]:
        """최근 실패 기록을 최신순으로 돌려준다."""
        query = {"source": source} if source else {}
        return list(self._collection.find(query).sort("occurred_at", -1).limit(limit))
