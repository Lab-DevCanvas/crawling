"""
ActivityRepository — `common_activities` 컬렉션에 대한 유일한 데이터 접근 지점.

역할/범위: MongoDB 쿼리(find/insert/update)는 이 파일 안에서만 작성한다. 서비스 계층과 라우터는
pymongo 문법을 몰라도 되고, 이 클래스의 메서드 시그니처(파이썬 값 in/out)만 알면 된다 — DB를 바꾸거나
쿼리를 최적화해도 이 파일만 고치면 되는 것이 레이어 분리의 목적(docs/layer-responsibilities.md 참고).

중복 방지: upsert_one()이 (source, source_native_id) 복합키로 update_one(..., upsert=True)를 수행한다.
DB 레벨 유니크 인덱스(src/api/core/db.py의 ensure_indexes)와 이 upsert 로직이 이중으로 중복을 막는다.
"""

from datetime import datetime, timezone

from bson import ObjectId
from pymongo.database import Database


class ActivityRepository:
    def __init__(self, db: Database):
        self._collection = db["common_activities"]

    def upsert_one(self, activity: dict) -> str:
        """(source, source_native_id) 기준으로 upsert. 반환값은 문서의 _id(문자열).

        신규 문서면 first_collected_at을 지금 시각으로 채우고, 기존 문서면 그대로 두고 last_seen_at만
        갱신한다 — "언제 처음 발견했는지"는 재수집돼도 덮어쓰지 않는다(감사 추적 목적).
        """
        now = datetime.now(timezone.utc)
        result = self._collection.find_one_and_update(
            {"source": activity["source"], "source_native_id": activity["source_native_id"]},
            {
                "$set": {**activity, "last_seen_at": now},
                "$setOnInsert": {"first_collected_at": now},
            },
            upsert=True,
            return_document=True,
        )
        return str(result["_id"])

    def upsert_many(self, activities: list[dict]) -> int:
        """여러 건을 순차 upsert하고 처리 건수를 반환한다.

        데모/초기 규모(사이트당 수십~수백 건)에서는 순차 upsert로 충분히 빠르다. 건수가 커지면
        bulk_write(UpdateOne(..., upsert=True) 목록)로 교체 — 이 메서드의 시그니처는 그대로 유지 가능.
        """
        count = 0
        for activity in activities:
            self.upsert_one(activity)
            count += 1
        return count

    def find_many(
        self,
        *,
        source: str | None = None,
        category: str | None = None,
        period_status: str | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[list[dict], int]:
        query: dict = {}
        if source:
            query["source"] = source
        if category:
            query["category"] = category
        if period_status:
            query["period_status"] = period_status

        total = self._collection.count_documents(query)
        cursor = self._collection.find(query).sort("last_seen_at", -1).skip(skip).limit(limit)
        return list(cursor), total

    def find_by_id(self, activity_id: str) -> dict | None:
        if not ObjectId.is_valid(activity_id):
            return None
        return self._collection.find_one({"_id": ObjectId(activity_id)})

    def delete_by_id(self, activity_id: str) -> bool:
        if not ObjectId.is_valid(activity_id):
            return False
        result = self._collection.delete_one({"_id": ObjectId(activity_id)})
        return result.deleted_count == 1
