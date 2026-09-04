"""
RawRepository — 사이트별 raw 컬렉션(raw_<source>)에 대한 유일한 데이터 접근 지점.

역할/범위: collector가 반환한 원본 아이템을 MongoDB에 upsert/조회하는 쿼리는 이 클래스 안에서만
작성한다. `scripts/run_collectors.py`는 메서드 시그니처(파이썬 값 in/out)만 알면 되고 pymongo
쿼리 문법을 몰라도 된다 — `ActivityRepository`(`src/common/repositories/activity_repository.py`)와
동일한 레이어 분리 원칙을 raw 저장에도 적용한다.

`src/common/repositories/`에 두는 이유는 `docs/layer-responsibilities.md` "repository 위치" 절
참고 — API 서버뿐 아니라 `scripts/run_collectors.py`도 쓰기 때문이다.

중복 방지: 컬렉션이 이미 source별로 나뉘어 있으므로 컬렉션 안에서는 source_native_id 단일 필드만
유니크하면 된다(common_activities처럼 source까지 묶을 필요 없음 — docs/mongodb-schema.md 참고).

이 클래스는 source를 문자열로 받는 범용 클래스다(등록된 소스의 upsert/find 로직 공유). 각 소스가
실제로 어떤 필드를 저장하는지, 원본 고유 ID 필드가 무엇인지는 `src/common/source_registry.py`의
`SOURCE_REGISTRY`가 명시한다 — `find_many_typed()`/`find_by_native_id_typed()`가 Mongo 문서를
그 레지스트리가 지정한 dataclass로 복원해서 돌려준다.
"""

import hashlib
import json
from dataclasses import fields as dataclass_fields
from datetime import datetime, timezone

from pymongo.database import Database

from src.common.source_registry import SOURCE_REGISTRY


class RawRepository:
    """`raw_<source>` 컬렉션 하나를 다루는 리포지토리. source마다 인스턴스를 하나씩 만든다."""

    def __init__(self, db: Database, source: str):
        self._source = source
        self._collection = db[f"raw_{source}"]
        spec = SOURCE_REGISTRY.get(source)
        self._native_id_field = spec.native_id_field if spec else None
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        self._collection.create_index("source_native_id", unique=True, name="uniq_source_native_id")

    def _native_id(self, item: dict) -> str:
        field = self._native_id_field
        if field and item.get(field) is not None:
            return str(item[field])
        # 고유 ID 필드가 없거나(SOURCE_REGISTRY에 None으로 등록) 값이 비어 있는 경우의 폴백
        # (data_go_kr처럼 사이트가 안정적인 ID를 안 주는 경우 — docs/mongodb-schema.md 참고).
        return hashlib.sha1(f"{item.get('title')}|{item.get('detail_url')}".encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _content_hash(item: dict) -> str:
        """collector가 반환한 원본 item 전체의 sha256 — 재수집 시 내용이 실제로 바뀌었는지 판별하는
        용도(Opportunity Collector 요구사항정의서의 RawOpportunity.content_hash에 대응, 0단계
        기반계약 정렬 작업). `json.dumps(..., sort_keys=True)`로 키 순서와 무관하게 값이 같으면
        항상 같은 해시가 나오게 한다. datetime 등 JSON으로 직렬화 안 되는 값이 섞여 있어도(예: 일부
        collector가 datetime을 미리 넣는 경우) 실패하지 않도록 default=str로 문자열화한다.

        ⚠️ 지금은 이 값을 계산해 저장만 한다 — "내용이 같으면 새 버전을 만들지 않는다"는 완전한
        버전 관리(RawOpportunity.raw_id별 버전 이력)는 아직 구현하지 않았다(여전히 upsert가 항상
        덮어쓴다). 그 부분은 별도 라운드로 남겨뒀다(logs/opportunity-collector.md 참고)."""
        serialized = json.dumps(item, sort_keys=True, ensure_ascii=False, default=str)
        return "sha256:" + hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def upsert_one(self, item: dict) -> str:
        """단건 upsert. 반환값은 문서의 source_native_id(다른 Repository의 upsert_one이 _id 문자열을
        반환하는 것과 다름 — raw 컬렉션은 애플리케이션에서 _id로 재조회할 일이 없어 native_id로 통일)."""
        now = datetime.now(timezone.utc)
        native_id = self._native_id(item)
        content_hash = self._content_hash(item)
        self._collection.find_one_and_update(
            {"source_native_id": native_id},
            {
                "$set": {
                    **item,
                    "source_native_id": native_id,
                    "content_hash": content_hash,
                    "last_seen_at": now,
                },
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

    def delete_by_native_id(self, native_id: str) -> bool:
        """잘못 수집된 원본 항목을 수동으로 삭제한다(`/raw/{source}/{native_id}` DELETE). 생성/수정
        API는 없다 — raw는 collector가 채우는 원본 보존 컬렉션이라 삭제만 수동 개입을 허용한다
        (docs/mongodb-schema.md "/raw/{source}" 절 참고). 반환값은 실제로 삭제됐는지 여부."""
        result = self._collection.delete_one({"source_native_id": native_id})
        return result.deleted_count == 1

    # ── 타입 조회(read-side typed access) ────────────────────────────────
    # 쓰기는 여전히 dict로 받는다(raw 보존 원칙). 아래는 읽기 전용 — dataclass가 모르는 필드는
    # 무시하고, dataclass가 기대하는 필드가 문서에 없으면 None으로 채워 예외 없이 동작한다.

    def _to_dto(self, doc: dict):
        spec = SOURCE_REGISTRY.get(self._source)
        if spec is None:
            return None
        kwargs = {f.name: doc.get(f.name) for f in dataclass_fields(spec.dto)}
        return spec.dto(**kwargs)

    def find_many_typed(self, *, skip: int = 0, limit: int = 50) -> tuple[list, int]:
        """find_many()와 동일하게 조회하되, SOURCE_REGISTRY에 등록된 dataclass로 변환해 반환한다.
        등록되지 않은 source면 빈 리스트를 반환한다(dict 버전인 find_many()를 대신 쓴다)."""
        docs, total = self.find_many(skip=skip, limit=limit)
        if self._source not in SOURCE_REGISTRY:
            return [], total
        return [self._to_dto(doc) for doc in docs], total

    def find_by_native_id_typed(self, native_id: str):
        doc = self.find_by_native_id(native_id)
        if doc is None:
            return None
        return self._to_dto(doc)
