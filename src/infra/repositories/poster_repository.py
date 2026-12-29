"""포스터별 인식 결과를 저장한다. 유료 호출 실패는 차감하고 로컬 인식은 차감하지 않는다."""

import logging
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from src.collectors.period import today_kst
from src.core.ports.poster_ocr import PosterOCR


class BudgetedOCR:
    def __init__(
        self,
        db: Database,
        engine: PosterOCR,
        limit: int,
        *,
        priority: bool = False,
        fallback: PosterOCR | None = None,
    ):
        self.collection = db["poster_ocr"]
        self.engine = engine
        self.limit = limit
        self.priority = priority
        self.fallback = fallback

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
        lease = {"_id": key, "until": now + timedelta(minutes=3), "text": {"$exists": False}}
        paid = self._reserve()
        if not paid and self.fallback is None:
            if not self.priority:
                self.collection.delete_one(lease)
            raise ValueError("월간 인식 한도 도달")
        engine = self.engine if paid else self.fallback
        assert engine is not None
        provider = "vision" if paid else "tesseract"
        try:
            text = engine.recognize(image)
            if not text.strip():
                raise ValueError("빈 인식 결과")
        except Exception:
            self.collection.delete_one(lease)
            logging.getLogger(__name__).warning("poster_ocr provider=%s status=failed", provider)
            raise
        self.collection.update_one(
            lease, {"$set": {"text": text, "provider": provider}, "$unset": {"until": ""}}
        )
        logging.getLogger(__name__).info(
            "poster_ocr provider=%s status=ok chars=%d", provider, len(text)
        )
        return text

    def _reserve(self) -> bool:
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
        return bool(self.collection.update_one(query, {"$inc": increment}).modified_count)
