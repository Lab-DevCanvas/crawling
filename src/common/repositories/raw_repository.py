"""
RawRepository — 사이트별 raw 컬렉션(raw_<source>)에 대한 유일한 데이터 접근 지점.

역할/범위: collector가 반환한 원본 아이템을 MongoDB에 upsert/조회하는 쿼리는 이 클래스 안에서만
작성한다. `scripts/run_collectors.py`는 메서드 시그니처(파이썬 값 in/out)만 알면 되고 pymongo
쿼리 문법을 몰라도 된다 — `ActivityRepository`(`src/common/repositories/activity_repository.py`)와
동일한 레이어 분리 원칙을 raw 저장에도 적용한다.

`src/api/repositories/`가 아니라 `src/common/repositories/`에 두는 이유: FastAPI 요청 처리 중에만
쓰이는 게 아니라 API 서버와 무관하게 단독 실행되는 `scripts/run_collectors.py`도 같은 클래스로
upsert하기 때문이다(`ActivityRepository`도 같은 이유로 이 폴더에 있다). `src/api/`는 "FastAPI
서버 계층"으로 범위가 고정돼 있어(`docs/directory-structure.md` 참고) collector/scripts가
`src.api`를 import하면 계층 경계가 흐려진다.

중복 방지: 컬렉션이 이미 source별로 나뉘어 있으므로 컬렉션 안에서는 source_native_id 단일 필드만
유니크하면 된다(common_activities처럼 source까지 묶을 필요 없음 — docs/mongodb-schema.md 참고).

이 클래스는 source를 문자열로 받는 범용 클래스다(11개 소스의 upsert/find 로직 공유). 각 소스가
실제로 어떤 필드를 저장하는지는 `src/common/dto/raw/`의 소스별 dataclass(`RAW_DTO_MAP`)가 명시한다
— `find_many_typed()`/`find_by_native_id_typed()`가 Mongo 문서를 그 dataclass로 복원해서 돌려준다.
"""

import hashlib
from dataclasses import fields as dataclass_fields
from datetime import datetime, timezone
from enum import Enum

from pymongo.database import Database

from src.common.dto.raw import RAW_DTO_MAP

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
    # 대외활동(공모전 제외)
    "linkareer_activity": "activity_id",
    "campuspick_activity": "activity_id",
    "allforyoung": "post_id",
}

# API 라우터(src/api/routers/raw.py)와 그 의존성(src/api/deps.py)이 함께 쓰는 소스명 Enum. 여기 두는
# 이유: RAW_ID_FIELDS 키 집합에서 직접 파생하므로 등록된 소스가 늘어나도 자동으로 갱신된다.
# `source` 경로 파라미터를 받는 모든 FastAPI 함수(라우터+의존성)가 str이 아닌 이 Enum을 써야
# 한다 — 의존성 함수 하나라도 `source: str`로 받으면 그 함수는 FastAPI가 경로 값을 검증하기 전에
# 먼저 호출되어(의존성 트리는 라우터 함수 자체보다 먼저 실행됨) 잘못된 소스명으로도
# RawRepository가 만들어지고 `raw_<오타>` 컬렉션이 실제로 생성돼버린다.
RawSource = Enum("RawSource", {name: name for name in sorted(RAW_ID_FIELDS)})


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

    # ── 타입 조회(read-side typed access) ────────────────────────────────
    # 쓰기는 여전히 dict로 받는다(raw 보존 원칙). 아래는 읽기 전용 — dataclass가 모르는 필드는
    # 무시하고, dataclass가 기대하는 필드가 문서에 없으면 None으로 채워 예외 없이 동작한다.

    def _to_dto(self, doc: dict):
        dto_cls = RAW_DTO_MAP.get(self._source)
        if dto_cls is None:
            return None
        kwargs = {f.name: doc.get(f.name) for f in dataclass_fields(dto_cls)}
        return dto_cls(**kwargs)

    def find_many_typed(self, *, skip: int = 0, limit: int = 50) -> tuple[list, int]:
        """find_many()와 동일하게 조회하되, RAW_DTO_MAP에 등록된 dataclass로 변환해 반환한다.
        등록된 DTO가 없는 source면 빈 리스트를 반환한다(dict 버전인 find_many()를 대신 쓴다)."""
        docs, total = self.find_many(skip=skip, limit=limit)
        if self._source not in RAW_DTO_MAP:
            return [], total
        return [self._to_dto(doc) for doc in docs], total

    def find_by_native_id_typed(self, native_id: str):
        doc = self.find_by_native_id(native_id)
        if doc is None:
            return None
        return self._to_dto(doc)
