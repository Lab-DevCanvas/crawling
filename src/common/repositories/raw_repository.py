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
        # 버전 이력 전용 컬렉션 — "교체되기 직전 상태"만 여기로 옮겨 보존한다(현재 버전은 여전히
        # 위 self._collection에 있다). 별도 컬렉션으로 둔 이유는 upsert_one()이 그동안 그래왔듯
        # `find_by_native_id()`/`find_many()` 등 기존 읽기 경로가 항상 "최신 문서 1건"만 보게
        # 하기 위함 — raw_<source> 컬렉션 자체의 구조(문서당 1건)를 바꾸지 않는다(0단계 잔여 격차
        # 해소, logs/opportunity-collector.md 참고).
        self._versions_collection = db[f"raw_{source}_versions"]
        spec = SOURCE_REGISTRY.get(source)
        self._native_id_field = spec.native_id_field if spec else None
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        self._collection.create_index("source_native_id", unique=True, name="uniq_source_native_id")
        # 버전 이력은 같은 native_id로 여러 건이 쌓이므로 유니크가 아니다 — 조회(특정 항목의 과거
        # 버전 전체)만 빠르게 하면 된다.
        self._versions_collection.create_index("source_native_id", name="idx_source_native_id")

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

        내용이 같으면(재수집인데 아무것도 안 바뀐 경우) 같은 해시가 나오므로, `upsert_one()`이
        이 값을 직전 저장값과 비교해 "진짜로 바뀐 재수집"만 버전 이력에 남긴다(아래 참고)."""
        serialized = json.dumps(item, sort_keys=True, ensure_ascii=False, default=str)
        return "sha256:" + hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def upsert_one(self, item: dict) -> str:
        """단건 upsert. 반환값은 문서의 source_native_id(다른 Repository의 upsert_one이 _id 문자열을
        반환하는 것과 다름 — raw 컬렉션은 애플리케이션에서 _id로 재조회할 일이 없어 native_id로 통일).

        **버전 관리**: 내용이 실제로 바뀐 재수집이면(직전 `content_hash`와 다르면), 교체되기 직전
        상태를 `raw_<source>_versions`로 옮겨 보존한 뒤 `version`을 1 증가시켜 저장한다. 내용이
        같으면(흔한 경우 — 하루 2회 재수집해도 대부분 안 바뀜) `version`은 그대로 두고
        `last_seen_at`만 갱신한다 — 매번 재수집할 때마다 동일한 버전을 계속 쌓지 않기 위함
        (Opportunity Collector 요구사항정의서 RawOpportunity 데이터 계약, REQ-F-002 처리 규칙
        "동일 source_id+source_item_id는 새 레코드가 아니라 새 버전으로 처리" 대응)."""
        now = datetime.now(timezone.utc)
        native_id = self._native_id(item)
        content_hash = self._content_hash(item)
        existing = self._collection.find_one({"source_native_id": native_id})

        if existing is None:
            version = 1
        elif existing.get("content_hash") != content_hash:
            version = existing.get("version", 1) + 1
            self._archive_version(existing, superseded_at=now)
        else:
            version = existing.get("version", 1)

        self._collection.find_one_and_update(
            {"source_native_id": native_id},
            {
                "$set": {
                    **item,
                    "source_native_id": native_id,
                    "content_hash": content_hash,
                    "version": version,
                    "raw_id": f"{self._source}:{native_id}:v{version}",
                    "last_seen_at": now,
                },
                "$setOnInsert": {"first_collected_at": now},
            },
            upsert=True,
        )
        return native_id

    def _archive_version(self, doc: dict, *, superseded_at: datetime) -> None:
        """`upsert_one()`이 내용 변경을 감지했을 때, 교체되기 직전의 `doc`(아직 최신이었던 버전)을
        `raw_<source>_versions`로 옮겨 보존한다. 새로 대체하는 버전 자체는 `self._collection`에
        그대로 남으므로(현재 최신 상태), 두 컬렉션을 합치면(현재+이력) 전체 버전 히스토리가
        재구성된다 — 매번 현재 버전까지 이중 저장하지 않기 위한 설계."""
        version = doc.get("version", 1)
        archived = {k: v for k, v in doc.items() if k != "_id"}
        archived["raw_id"] = f"{self._source}:{doc['source_native_id']}:v{version}"
        archived["superseded_at"] = superseded_at
        self._versions_collection.insert_one(archived)

    def find_versions_by_native_id(self, native_id: str) -> list[dict]:
        """`native_id` 하나의 과거(교체된) 버전 전체를 오래된 순으로 반환한다 — 현재 최신 버전은
        여기 없다(`find_by_native_id()`로 따로 조회, 위 `_archive_version()` 설계 참고)."""
        return list(self._versions_collection.find({"source_native_id": native_id}).sort("version", 1))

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
        (docs/mongodb-schema.md "/raw/{source}" 절 참고). 반환값은 실제로 삭제됐는지 여부.

        과거 버전 이력(`raw_<source>_versions`)도 함께 지운다 — "잘못 수집된 항목"이면 그 이력도
        같이 틀렸을 가능성이 높고, 남겨둬도 이미 사라진 native_id를 가리키는 고아 데이터가 될
        뿐이다."""
        result = self._collection.delete_one({"source_native_id": native_id})
        self._versions_collection.delete_many({"source_native_id": native_id})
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
