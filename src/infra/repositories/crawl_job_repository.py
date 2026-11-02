"""
CrawlJobRepository — `crawl_jobs` 컬렉션에 대한 유일한 데이터 접근 지점.

역할/범위: 수동 크롤링 트리거 API(`/crawl-jobs`, `src/api/routers/crawl_jobs.py`)가 만드는 비동기
작업의 상태(대기/실행중/완료/실패)와 결과를 MongoDB에 저장한다 — 서버가 재시작돼도 작업 이력이
남아있어야 하기 때문에 인메모리 대신 MongoDB에 둔다. `ActivityRepository`/`RawRepository`와
동일하게 `src/infra/repositories/`에 둔다 — 지금은 API 서버만 쓰지만, 다른 리포지토리와 위치를
통일해 "repository는 예외 없이 전부 src/infra/repositories/에 둔다"는 판단 기준을 유지한다
(docs/layer-responsibilities.md 참고).
"""

from datetime import UTC, datetime

from bson import ObjectId
from pymongo.database import Database

from src.shared.config import get_settings

_CREATED_AT_INDEX = "idx_created_at"
_ACTIVE_STATUSES = ("pending", "running")


class CrawlJobRepository:
    def __init__(self, db: Database):
        self._collection = db["crawl_jobs"]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        # find_active_by_source()가 (source, status)로 조회하므로 복합 인덱스를 둔다. created_at은
        # 이력이 쌓였을 때 최신순 정렬/조회용(현재는 GET이 단건 조회뿐이라 당장 필요하진 않지만,
        # 목록 API가 추가될 걸 대비해 raw/common 컬렉션과 동일하게 미리 갖춰둔다).
        self._collection.create_index([("source", 1), ("status", 1)], name="idx_source_status")
        self._ensure_retention()
        # 같은 회차를 두 번 기록해도 소스마다 한 건만 남는다. 회차 식별자가 없는 이력(수동 트리거)은
        # 대상이 아니다.
        self._collection.create_index(
            [("source", 1), ("round_id", 1)],
            unique=True,
            partialFilterExpression={"round_id": {"$type": "string"}},
            name="uniq_source_round",
        )

    def find_active_by_source(self, source: str) -> dict | None:
        """같은 source에 이미 진행 중(pending/running)인 job이 있으면 그 문서를 반환한다 —
        동일 source에 대한 중복 트리거를 막는 데 쓴다(crawl_job_service.py 참고)."""
        return self._collection.find_one(
            {"source": source, "status": {"$in": list(_ACTIVE_STATUSES)}}
        )

    def _ensure_retention(self) -> None:
        """작업 이력의 보관 기간을 건다. 저장소의 로그 보관 정책과 같은 값이다.

        같은 이름의 일반 인덱스가 이미 있으면 먼저 지운다. 옵션만 다른 인덱스를 같은 이름으로 만들면
        저장소가 거절하고, 그러면 API 기동과 수집이 함께 실패한다. 이 인덱스는 조회용이기도 해서
        지웠다 만드는 짧은 사이에도 조회가 실패하지는 않는다.
        """
        days = get_settings().collection_record_retention_days
        seconds = days * 86400
        current = self._collection.index_information().get(_CREATED_AT_INDEX)
        if current is not None and current.get("expireAfterSeconds") != seconds:
            self._collection.drop_index(_CREATED_AT_INDEX)
        self._collection.create_index(
            "created_at", name=_CREATED_AT_INDEX, expireAfterSeconds=seconds
        )

    def create(self, target: str) -> str:
        """작업을 "pending" 상태로 생성하고 문서 id(문자열)를 반환한다. `target`은 소스명 하나 또는
        전체 소스를 뜻하는 "all"이다."""
        now = datetime.now(UTC)
        doc = {
            "source": target,
            "status": "pending",
            "created_at": now,
            "updated_at": now,
            "started_at": None,
            "finished_at": None,
            "result": None,
            "error": None,
        }
        result = self._collection.insert_one(doc)
        return str(result.inserted_id)

    def find_by_id(self, job_id: str) -> dict | None:
        if not ObjectId.is_valid(job_id):
            return None
        return self._collection.find_one({"_id": ObjectId(job_id)})

    def mark_running(self, job_id: str) -> None:
        now = datetime.now(UTC)
        self._collection.update_one(
            {"_id": ObjectId(job_id)},
            {"$set": {"status": "running", "started_at": now, "updated_at": now}},
        )

    def mark_completed(self, job_id: str, result: dict) -> None:
        now = datetime.now(UTC)
        self._collection.update_one(
            {"_id": ObjectId(job_id)},
            {
                "$set": {
                    "status": "completed",
                    "result": result,
                    "finished_at": now,
                    "updated_at": now,
                }
            },
        )

    def mark_partial(self, job_id: str, result: dict) -> None:
        """끝났지만 대상 일부를 받지 못했다."""
        now = datetime.now(UTC)
        self._collection.update_one(
            {"_id": ObjectId(job_id)},
            {
                "$set": {
                    "status": "partial",
                    "result": result,
                    "finished_at": now,
                    "updated_at": now,
                }
            },
        )

    def record_round(
        self, source: str, round_id: str, status: str, result: dict, error: str | None
    ) -> str:
        """오케스트레이터 회차 하나의 결과를 기록한다. 같은 (소스, 회차)면 새로 만들지 않고 덮는다 —
        기록 작업이 다시 돌아도 이력이 두 벌 생기지 않는다."""
        now = datetime.now(UTC)
        doc = self._collection.find_one_and_update(
            {"source": source, "round_id": round_id},
            {
                "$set": {
                    "status": status,
                    "result": result,
                    "error": error,
                    "started_at": now,
                    "finished_at": now,
                    "updated_at": now,
                },
                "$setOnInsert": {"created_at": now},
            },
            upsert=True,
            return_document=True,
        )
        assert doc is not None  # upsert=True + return_document=True는 항상 문서를 반환한다
        return str(doc["_id"])

    def mark_failed(self, job_id: str, error: str) -> None:
        now = datetime.now(UTC)
        self._collection.update_one(
            {"_id": ObjectId(job_id)},
            {"$set": {"status": "failed", "error": error, "finished_at": now, "updated_at": now}},
        )
