"""
RawRepository — 사이트별 raw 컬렉션(raw_<source>)에 대한 유일한 데이터 접근 지점.

역할/범위: collector가 반환한 원본 아이템을 MongoDB에 upsert/조회하는 쿼리는 이 클래스 안에서만
작성한다. `scripts/run_collectors.py`는 이 클래스의 메서드 시그니처(파이썬 값 in/out)만 알면 되고
pymongo 쿼리 문법을 몰라도 된다 — `src/api/repositories/activity_repository.py`(ActivityRepository)와
완전히 같은 레이어 분리 원칙을 raw 저장에도 그대로 적용한 것이다(2026-08-24, 사용자 확정 — 이전에는
`src/common/raw_store.py`의 함수형 API였으나, API 서버 레이어 패턴과 구조를 통일하기 위해 클래스로
격상했다).

**왜 `src/api/repositories/`가 아니라 `src/common/repositories/`인가**: `ActivityRepository`는
FastAPI 요청 처리 중에만 쓰이지만, `RawRepository`는 `scripts/run_collectors.py`(수집 파이프라인,
API 서버와 무관하게 단독 실행됨)가 쓴다. `src/api/`는 "FastAPI 서버 계층"으로 범위가 고정돼 있어
(`docs/directory-structure.md` 참고) collector/scripts가 `src.api`를 import하게 만들면 계층 경계가
흐려진다. 그래서 collector와 api 양쪽이 같이 쓰는 `src/common/`에 두되, 클래스 설계와 메서드 이름
패턴(`upsert_one`/`upsert_many`/`find_many`)은 `ActivityRepository`와 의도적으로 맞췄다
(`docs/layer-responsibilities.md` "신규 도메인을 추가할 때" 절과 동일한 재사용 원칙).

중복 방지: 컬렉션이 이미 source별로 나뉘어 있으므로 컬렉션 안에서는 source_native_id 단일 필드만
유니크하면 된다(common_activities처럼 source까지 묶을 필요 없음 — docs/mongodb-schema.md 참고).
"""

import hashlib
from datetime import datetime, timezone

from pymongo.database import Database

# 각 collector 원본 아이템에서 "이 사이트 안에서의 고유 ID"를 뽑아내는 필드명.
# 필드가 없거나(None) 그 필드에 값이 없는 소스는 title+detail_url 해시로 폴백한다(아래 _native_id).
RAW_ID_FIELDS: dict[str, str | None] = {
    "bokjiro": "service_id",
    "youthcenter": "policy_id",
    "linkareer": "activity_id",
    "allcon": "contest_id",
    "campuspick": "contest_id",
    "data_go_kr": None,
    "saramin": "source_job_id",
    "jobkorea": "source_job_id",
    # 대외활동(공모전 제외, 2026-08-24 추가 — docs/migration.md 참고)
    "linkareer_activity": "activity_id",
    "campuspick_activity": "activity_id",
    "allforyoung": "post_id",
}


class RawRepository:
    """`raw_<source>` 컬렉션 하나를 다루는 리포지토리. source마다 인스턴스를 하나씩 만든다."""

    def __init__(self, db: Database, source: str):
        self._source = source
        self._collection = db[f"raw_{source}"]
        self._native_id_field = RAW_ID_FIELDS.get(source)
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        self._collection.create_index("source_native_id", unique=True, name="uniq_source_native_id")

    def _native_id(self, item: dict) -> str:
        field = self._native_id_field
        if field and item.get(field) is not None:
            return str(item[field])
        # 고유 ID 필드가 없거나(RAW_ID_FIELDS에 None으로 등록) 값이 비어 있는 경우의 폴백
        # (data_go_kr처럼 사이트가 안정적인 ID를 안 주는 경우 — docs/mongodb-schema.md 참고).
        return hashlib.sha1(f"{item.get('title')}|{item.get('detail_url')}".encode("utf-8")).hexdigest()[:16]

    def upsert_one(self, item: dict) -> str:
        """단건 upsert. 반환값은 문서의 source_native_id(다른 Repository의 upsert_one이 _id 문자열을
        반환하는 것과 다름 — raw 컬렉션은 애플리케이션에서 _id로 재조회할 일이 없어 native_id로 통일)."""
        now = datetime.now(timezone.utc)
        native_id = self._native_id(item)
        self._collection.find_one_and_update(
            {"source_native_id": native_id},
            {
                "$set": {**item, "source_native_id": native_id, "last_seen_at": now},
                "$setOnInsert": {"first_collected_at": now},
            },
            upsert=True,
        )
        return native_id

    def upsert_many(self, items: list[dict]) -> int:
        """여러 건을 순차 upsert하고 처리 건수를 반환한다. 데모/초기 규모(사이트당 수십~수백 건)에서는
        순차 upsert로 충분히 빠르다 — 건수가 커지면 bulk_write(UpdateOne(..., upsert=True) 목록)로
        교체(`ActivityRepository.upsert_many()`와 동일한 확장 메모)."""
        return sum(1 for item in items if self.upsert_one(item))

    def find_many(self, *, skip: int = 0, limit: int = 50) -> tuple[list[dict], int]:
        total = self._collection.count_documents({})
        cursor = self._collection.find({}).sort("last_seen_at", -1).skip(skip).limit(limit)
        return list(cursor), total

    def find_by_native_id(self, native_id: str) -> dict | None:
        return self._collection.find_one({"source_native_id": native_id})
