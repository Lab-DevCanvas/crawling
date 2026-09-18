"""
SourceConfigRepository — `source_configs` 컬렉션에 대한 유일한 데이터 접근 지점.

역할/범위: MongoDB 쿼리는 이 파일 안에서만 작성한다(다른 repository와 동일한 레이어 분리 원칙,
docs/layer-responsibilities.md 참고). `src/infra/repositories/`에 두는 이유도 동일하다 —
`src/core/services/crawl_runner.py`가 API 서버 없이도 이 클래스로 조회해야 하기 때문
(RawRepository/ActivityRepository와 같은 판단 기준).

키: `source_id` 하나로 문서 하나가 결정된다(유니크 인덱스). 삭제 API는 없다 — 소스 운영 이력은
"비활성화"로 남기는 것이 감사 추적에 맞다(REQ-F-001 "소스 활성화·비활성화 이력" 요구사항).
"""

from dataclasses import fields as dataclass_fields
from datetime import datetime, timezone

from pymongo.database import Database

from src.core.types.persistence.source_config import SourceConfig


class SourceConfigRepository:
    def __init__(self, db: Database):
        self._collection = db["source_configs"]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        self._collection.create_index("source_id", unique=True, name="uniq_source_id")

    def upsert(self, source_id: str, fields: dict) -> dict:
        """소스 하나를 등록하거나 기존 값을 갱신한다(REQ-F-001 "등록·수정"). `fields`는
        `SourceConfigCreate`(name/collection_type/base_url/schedule/rate_limit)에서 온 값만
        담고, `policy_status`/`enabled`는 별도 메서드(set_policy_status/set_enabled)로만
        바꾼다 — 정책 승인 규칙을 이 메서드 하나로 우회하지 못하게 하기 위함."""
        now = datetime.now(timezone.utc)
        result = self._collection.find_one_and_update(
            {"source_id": source_id},
            {
                "$set": {**fields, "source_id": source_id, "updated_at": now},
                "$setOnInsert": {
                    "created_at": now,
                    "policy_status": "PENDING",
                    "enabled": False,
                },
            },
            upsert=True,
            return_document=True,
        )
        assert result is not None
        return result

    def find_by_id(self, source_id: str) -> dict | None:
        return self._collection.find_one({"source_id": source_id})

    def find_many(self) -> list[dict]:
        return list(self._collection.find({}).sort("source_id", 1))

    def set_policy_status(self, source_id: str, policy_status: str) -> dict | None:
        now = datetime.now(timezone.utc)
        return self._collection.find_one_and_update(
            {"source_id": source_id},
            {"$set": {"policy_status": policy_status, "updated_at": now}},
            return_document=True,
        )

    def set_enabled(self, source_id: str, enabled: bool) -> dict | None:
        now = datetime.now(timezone.utc)
        return self._collection.find_one_and_update(
            {"source_id": source_id},
            {"$set": {"enabled": enabled, "updated_at": now}},
            return_document=True,
        )

    def is_enabled(self, source_id: str) -> bool:
        """`crawl_runner`가 실행 직전에 묻는 질문 — "이 소스, 지금 수집해도 되는가?"

        레코드가 아예 없으면(운영자가 아직 SourceConfig로 관리하기 시작하지 않은 기존 소스)
        기존 동작을 보존하기 위해 True를 반환한다 — 이 컬렉션을 새로 도입했다고 해서 이미 운영
        중인 11개 소스의 수집이 갑자기 전부 멈추면 안 된다(0단계 갭 해소 작업의 안전 조건,
        logs/opportunity-collector.md 참고).
        """
        doc = self.find_by_id(source_id)
        if doc is None:
            return True
        return bool(doc.get("enabled", False))

    def _to_dto(self, doc: dict) -> SourceConfig:
        kwargs = {f.name: doc.get(f.name) for f in dataclass_fields(SourceConfig)}
        return SourceConfig(**kwargs)  # type: ignore[arg-type]

    def find_by_id_typed(self, source_id: str) -> SourceConfig | None:
        doc = self.find_by_id(source_id)
        return self._to_dto(doc) if doc else None

    def find_many_typed(self) -> list[SourceConfig]:
        return [self._to_dto(doc) for doc in self.find_many()]
