"""포스터 해시별 인식 결과와 월별 요청 예약을 저장한다. 실패한 호출도 예산에 포함한다."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256

from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from src.collectors.period import today_kst
from src.core.ports.poster_ocr import PosterOCR


class BudgetedOCR:
    def __init__(self, db: Database, engine: PosterOCR, limit: int, *, priority: bool = False):
        self.collection = db["poster_ocr"]
        self.engine = engine
        self.limit = limit
        self.priority = priority

    def recognize(self, image: bytes) -> str:
        key = sha256(image).hexdigest()
        now = datetime.now(UTC)
        try:
            self.collection.update_one(
                {"_id": key, "text": {"$exists": False}, "until": {"$not": {"$gt": now}}},
                {"$set": {"until": now + timedelta(minutes=3)}},
                upsert=True,
            )
        except DuplicateKeyError:
            cached = self.collection.find_one({"_id": key}) or {}
            if "text" not in cached:
                raise ValueError("인식 처리 중") from None
            return cached["text"]
        month = today_kst().strftime("budget-%Y-%m")
        self.collection.update_one(
            {"_id": month}, {"$setOnInsert": {"used": 0, "standard_used": 0}}, upsert=True
        )
        # 기존 월 문서의 미분류 사용분은 일반 요청으로 계산한다.
        self.collection.update_one(
            {"_id": month, "standard_used": {"$exists": False}},
            [{"$set": {"standard_used": "$used"}}],
        )
        query: dict = {"_id": month, "used": {"$lt": self.limit}}
        increment = {"used": 1}
        if not self.priority:
            query["standard_used"] = {"$lt": (self.limit + 3) // 4}
            increment["standard_used"] = 1
        if not self.collection.update_one(query, {"$inc": increment}).modified_count:
            if not self.priority:
                self.collection.delete_one(
                    {"_id": key, "until": now + timedelta(minutes=3), "text": {"$exists": False}}
                )
            raise ValueError("월간 인식 한도 도달")
        text = self.engine.recognize(image)
        self.collection.update_one({"_id": key}, {"$set": {"text": text}, "$unset": {"until": ""}})
        return text
