"""공개 공고를 BSON으로 캐싱한다. Redis 장애 중에도 무효화가 남도록 활성 버전은 MongoDB가 소유한다."""

import logging
from collections.abc import Callable
from functools import lru_cache
from time import perf_counter
from uuid import uuid4

from bson import BSON
from bson.errors import BSONError
from pymongo.database import Database
from pymongo.errors import PyMongoError
from redis import Redis
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)
VERSION_ID = "public-activities"


@lru_cache(maxsize=4)
def redis_client(url: str) -> Redis:
    return Redis.from_url(
        url, socket_connect_timeout=0.1, socket_timeout=0.15, retry_on_timeout=False
    )


def invalidate(db: Database, *, session=None) -> None:
    db.cache_versions.update_one(
        {"_id": VERSION_ID}, {"$set": {"version": uuid4().hex}}, upsert=True, session=session
    )


class ActivityCache:
    def __init__(self, db: Database, client: Redis):
        self.db = db
        self.client = client

    def _version(self) -> str:
        row = self.db.cache_versions.find_one({"_id": VERSION_ID})
        return row["version"] if row else "initial"

    def _key(self, version: str, key: str) -> str:
        return f"activities:v1:{self.db.name}:{version}:{key}"

    def read(self, key: str, ttl: int, load: Callable[[], dict]) -> dict:
        start = perf_counter()
        status = "error"
        try:
            try:
                # 개인 점수 키 자체에 공개 후보 세대가 있어 버전 조회를 반복하지 않는다.
                name = self._key("member" if key.startswith("personal:") else self._version(), key)
                data = self.client.get(name)
                if isinstance(data, bytes):
                    value = BSON(data).decode()
                    status = "hit"
                    return value
            except (RedisError, BSONError, PyMongoError):
                return load()
            value = load()
            try:
                self.client.set(name, BSON.encode(value), ex=ttl)
                status = "miss"
            except (RedisError, BSONError):
                pass
            return value
        finally:
            logger.info(
                "activity_cache kind=%s status=%s elapsed_ms=%.2f",
                key.split(":")[0],
                status,
                (perf_counter() - start) * 1000,
            )

    def refresh(self, populate: Callable[["StagingCache"], None]) -> None:
        """준비 중 비공개 전환이나 다른 갱신이 있었으면 이전 결과로 덮지 않는다."""
        previous = self._version()
        version = uuid4().hex
        staging = StagingCache(self.client, self._key(version, ""))
        populate(staging)
        if not staging.keys or self.client.exists(*staging.keys) != len(staging.keys):
            raise RuntimeError("캐시 사전 생성 검증 실패")
        result = self.db.cache_versions.update_one(
            {"_id": VERSION_ID, "version": None if previous == "initial" else previous},
            {"$set": {"version": version}},
            upsert=previous == "initial",
        )
        if not result.matched_count and result.upserted_id is None:
            raise RuntimeError("준비 도중 공개 공고 버전 변경")


class StagingCache:
    """사전 생성은 장애를 전파해 불완전한 버전의 활성화를 막는다."""

    def __init__(self, client: Redis, prefix: str):
        self.client = client
        self.prefix = prefix
        self.keys: list[str] = []

    def read(self, key: str, ttl: int, load: Callable[[], dict]) -> dict:
        value = load()
        self.client.set(self.prefix + key, BSON.encode(value), ex=ttl)
        self.keys.append(self.prefix + key)
        return value
