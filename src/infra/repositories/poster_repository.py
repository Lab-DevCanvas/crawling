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
        if self.limit <= 0:
            return False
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


class VerifiedPosters:
    """정상 TLS 연결로 확보한 기업 포스터를 동일 주소에만 사용한다."""

    def __init__(self, db: Database):
        self.images = db["verified_posters"]

    def save(self, url: str, image: bytes) -> None:
        self.images.create_index("expires", expireAfterSeconds=0)
        self.images.replace_one(
            {"_id": url},
            {
                "_id": url,
                "image": image,
                "sha256": sha256(image).hexdigest(),
                "expires": datetime.now(UTC) + timedelta(days=45),
            },
            upsert=True,
        )

    def get(self, url: str) -> bytes | None:
        row = self.images.find_one({"_id": url, "expires": {"$gt": datetime.now(UTC)}})
        if row and sha256(row["image"]).hexdigest() == row["sha256"]:
            return row["image"]
        return None


class PosterRetries:
    """최근 원본의 빈 본문을 대기열로 사용하고 이미지 목록별 시도 횟수를 기록한다."""

    def __init__(self, db: Database):
        self.jobs = db["poster_retries"]

    def claim(self, source: str, native_id: str, urls: list[str]) -> str | None:
        key = sha256(repr((source, native_id, urls)).encode()).hexdigest()
        now = datetime.now(UTC)
        try:
            self.jobs.update_one(
                {"_id": key, "next": {"$not": {"$gt": now}}, "attempts": {"$not": {"$gte": 3}}},
                {
                    "$inc": {"attempts": 1},
                    "$set": {
                        "source": source,
                        "native_id": native_id,
                        "next": now + timedelta(hours=3),
                        "status": "running",
                    },
                },
                upsert=True,
            )
        except DuplicateKeyError:
            return None
        return key

    def finish(self, key: str, status: str) -> None:
        self.jobs.update_one({"_id": key}, {"$set": {"status": status}})


class PosterAudits:
    """인식 캐시와 같은 원문만 고르고, 새 판독과 이미지 변경을 별개 작업으로 추적한다."""

    def __init__(self, db: Database):
        self.jobs = db["poster_audits"]
        self.cache = db["poster_ocr"]

    def texts(self) -> dict[str, str]:
        return {
            str(row["_id"]): row["text"].strip()
            for row in self.cache.find({"text": {"$type": "string"}}, {"text": 1})
            if row["text"].strip()
        }

    def claim(self, key: str) -> bool:
        now = datetime.now(UTC)
        try:
            self.jobs.update_one(
                {
                    "_id": key,
                    "status": {"$nin": ["corrected", "checked", "uncertain"]},
                    "next": {"$not": {"$gt": now}},
                    "attempts": {"$not": {"$gte": 3}},
                },
                {
                    "$set": {"status": "running", "next": now + timedelta(hours=3)},
                    "$inc": {"attempts": 1},
                },
                upsert=True,
            )
        except DuplicateKeyError:
            return False
        return True

    def finish(self, key: str, status: str) -> None:
        self.jobs.update_one(
            {"_id": key}, {"$set": {"status": status, "checked_at": datetime.now(UTC)}}
        )
