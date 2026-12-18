"""
RawRepository — 사이트별 raw 컬렉션(raw_<source>)에 대한 유일한 데이터 접근 지점.

역할/범위: collector가 반환한 원본 아이템을 MongoDB에 upsert/조회하는 쿼리는 이 클래스 안에서만
작성한다. `scripts/run_collectors.py`는 메서드 시그니처(파이썬 값 in/out)만 알면 되고 pymongo
쿼리 문법을 몰라도 된다 — `ActivityRepository`(`src/infra/repositories/activity_repository.py`)와
동일한 레이어 분리 원칙을 raw 저장에도 적용한다.

`src/infra/repositories/`에 두는 이유는 `docs/layer-responsibilities.md`
"repository는 전부 `src/infra/repositories/`에 둔다" 절 참고 — API 서버뿐 아니라
`scripts/run_collectors.py`도 쓰기 때문이다.

중복 방지: 컬렉션이 이미 source별로 나뉘어 있으므로 컬렉션 안에서는 source_native_id 단일 필드만
유니크하면 된다(common_activities처럼 source까지 묶을 필요 없음 — docs/mongodb-schema.md 참고).

이 클래스는 source를 문자열로 받는 범용 클래스다(등록된 소스의 upsert/find 로직 공유). 각 소스가
실제로 어떤 필드를 저장하는지, 원본 고유 ID 필드가 무엇인지는 `src/collectors/registry.py`의
`SOURCE_REGISTRY`가 명시한다 — `find_many_typed()`/`find_by_native_id_typed()`가 Mongo 문서를
그 레지스트리가 지정한 dataclass로 복원해서 돌려준다.
"""

import hashlib
import json
from dataclasses import fields as dataclass_fields
from datetime import UTC, datetime

from pymongo import UpdateOne
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from src.collectors.registry import SOURCE_REGISTRY

#: 수집 내용이 아니라 저장소가 관리하는 필드.
_META_FIELDS = frozenset(
    {
        "_id",
        "source_native_id",
        "content_hash",
        "version",
        "raw_id",
        "first_collected_at",
        "last_seen_at",
    }
)

#: 원문이 그대로여도 조회할 때마다 바뀌는 필드. 새 버전을 만들지 않고 현재 문서에 최신 값만 쓴다.
#: 버전으로 쌓으면 조회수 하나 때문에 본문 전체가 하루 두 번 복제된다.
_VOLATILE_FIELDS = frozenset({"view_count", "raw_dday"})

#: 쉼표로 이은 분류 목록. 사이트가 호출마다 순서를 바꿔 돌려주므로 순서는 내용으로 보지 않는다.
_UNORDERED_FIELDS = frozenset(
    {"keyword", "life_cycle", "interest_theme", "target_characteristic", "provision_method"}
)

#: 한 번에 읽고 쓰는 문서 수.
_BATCH_SIZE = 200


def _comparable(field: str, value: object) -> object:
    if field in _UNORDERED_FIELDS and isinstance(value, str):
        return sorted(part.strip() for part in value.split(","))
    return value


class RawRepository:
    """`raw_<source>` 컬렉션 하나를 다루는 리포지토리. source마다 인스턴스를 하나씩 만든다."""

    def __init__(self, db: Database, source: str, *, ensure_indexes: bool = True):
        self._source = source
        self._collection = db[f"raw_{source}"]
        # 버전 이력 전용 컬렉션 — "교체되기 직전 상태"만 여기로 옮겨 보존한다(현재 버전은 여전히
        # 위 self._collection에 있다). 별도 컬렉션으로 둔 이유는 `find_by_native_id()`/
        # `find_many()` 등 읽기 경로가 항상 "최신 문서 1건"만 보게 하기 위함 — raw_<source>
        # 컬렉션 자체의 구조(문서당 1건)를 바꾸지 않는다.
        self._versions_collection = db[f"raw_{source}_versions"]
        spec = SOURCE_REGISTRY.get(source)
        self._native_id_field = spec.native_id_field if spec else None
        if ensure_indexes:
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
        return hashlib.sha1(f"{item.get('title')}|{item.get('detail_url')}".encode()).hexdigest()[
            :16
        ]

    @staticmethod
    def _content_hash(item: dict) -> str:
        """원본 item의 sha256 — 재수집 시 내용이 실제로 바뀌었는지 판별하는 용도. 저장소가 관리하는
        필드와 `_VOLATILE_FIELDS`는 빼고 `_UNORDERED_FIELDS`는 순서를 무시한다.
        `json.dumps(..., sort_keys=True)`로 키 순서와 무관하게 값이 같으면 항상 같은 해시가 나오게 한다.
        datetime 등 JSON으로 직렬화 안 되는 값이 섞여 있어도(예: 일부
        collector가 datetime을 미리 넣는 경우) 실패하지 않도록 default=str로 문자열화한다.

        "바뀌었는가"는 저장된 `content_hash`가 아니라 저장된 **문서에서 다시 계산한 값**과 비교한다
        (`_unchanged()`). 저장된 값은 그 버전을 만들 때의 계산 규칙을 따르므로, 규칙이 바뀐 뒤 그
        값과 비교하면 모든 문서가 한꺼번에 새 버전이 된다."""
        content = {
            key: _comparable(key, value)
            for key, value in item.items()
            if key not in _META_FIELDS and key not in _VOLATILE_FIELDS
        }
        serialized = json.dumps(content, sort_keys=True, ensure_ascii=False, default=str)
        return "sha256:" + hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def _unchanged(self, existing: dict, content_hash: str) -> bool:
        return self._content_hash(existing) == content_hash

    @staticmethod
    def _seen_update(item: dict, existing: dict, now: datetime) -> dict:
        """내용이 같은 재수집에서 쓸 값 — 마지막 확인 시각과 달라진 `_VOLATILE_FIELDS`."""
        changed = {
            key: item[key]
            for key in _VOLATILE_FIELDS
            if key in item and item[key] != existing.get(key)
        }
        return {"$set": {**changed, "last_seen_at": now}}

    # upsert_one()이 "내용 변경으로 인한 버전 전환" 경합(_claim_version_transition())을 재시도하는
    # 최대 횟수 — 동시에 같은 (source, native_id)를 여러 프로세스가 upsert하는 극히 드문 경우에만
    # 의미가 있다(하루 2회 크론 + 수동 트리거의 same-source 중복 실행 방지 가드가 이미 있어 실무상
    # 거의 안 일어남). 무한 루프 방지용 안전장치일 뿐이라 값 자체는 크게 중요하지 않다.
    _MAX_VERSION_TRANSITION_RETRIES = 5

    def upsert_one(self, item: dict) -> str:
        """단건 upsert. 반환값은 문서의 source_native_id(다른 Repository의 upsert_one이 _id 문자열을
        반환하는 것과 다름 — raw 컬렉션은 애플리케이션에서 _id로 재조회할 일이 없어 native_id로 통일).

        **버전 관리**: 내용이 실제로 바뀐 재수집이면(직전 `content_hash`와 다르면), 교체되기 직전
        상태를 `raw_<source>_versions`로 옮겨 보존한 뒤 `version`을 1 증가시켜 저장한다. 내용이
        같으면(흔한 경우 — 하루 2회 재수집해도 대부분 안 바뀜) `version`은 그대로 두고
        `last_seen_at`과 조회수 같은 변동 필드만 갱신한다 — 매번 재수집할 때마다 동일한 버전을 계속 쌓지 않기 위함
        (같은 (source, source_native_id)는 새 레코드가 아니라 새 버전으로 처리한다).

        **동시성**: "내용이 바뀌었는지" 판단은 읽고-쓰는 두 단계라 그 자체로는 원자적이지 않지만,
        실제 버전 전환(교체 직전 상태를 이력으로 옮기고 version을 올리는 것)은
        `_claim_version_transition()`이 낙관적 동시성 제어(직전에 읽은 `_id`+`content_hash`가
        그 사이 안 바뀌었을 때만 갱신 성공)로 수행한다 — 두 프로세스가 동시에 같은 항목을 재수집해도
        버전 이력에 중복 항목이 생기지 않는다."""
        native_id = self._native_id(item)
        content_hash = self._content_hash(item)

        for _ in range(self._MAX_VERSION_TRANSITION_RETRIES):
            existing = self._collection.find_one({"source_native_id": native_id})

            if existing is None:
                if self._insert_first_version(item, native_id, content_hash):
                    return native_id
                continue  # 그 사이 다른 프로세스가 먼저 insert함 — 다시 읽어서 재시도

            if self._unchanged(existing, content_hash):
                # 내용 동일. 여러 프로세스가 동시에 해도 같은 방향으로만 쓰므로(멱등) 낙관적 잠금
                # 없이도 안전하다.
                self._collection.update_one(
                    {"_id": existing["_id"]}, self._seen_update(item, existing, datetime.now(UTC))
                )
                return native_id

            if self._claim_version_transition(item, existing, native_id, content_hash):
                return native_id
            # claim 실패 = 그 사이 다른 프로세스가 먼저 버전을 올림 — 최신 상태를 다시 읽어 재시도

        raise RuntimeError(
            f"raw_{self._source}: '{native_id}' 버전 전환 경합이 "
            f"{self._MAX_VERSION_TRANSITION_RETRIES}회 재시도 후에도 해소되지 않음"
        )

    def _insert_first_version(self, item: dict, native_id: str, content_hash: str) -> bool:
        """이 native_id의 첫 저장(버전 1)을 시도한다. 그 사이 다른 프로세스가 먼저 만들었으면
        유니크 인덱스(`uniq_source_native_id`) 위반으로 실패하고 False를 반환한다(호출부가
        재시도)."""
        now = datetime.now(UTC)
        try:
            self._collection.insert_one(
                {
                    **item,
                    "source_native_id": native_id,
                    "content_hash": content_hash,
                    "version": 1,
                    "raw_id": f"{self._source}:{native_id}:v1",
                    "first_collected_at": now,
                    "last_seen_at": now,
                }
            )
            return True
        except DuplicateKeyError:
            return False

    def _claim_version_transition(
        self,
        item: dict,
        existing: dict,
        native_id: str,
        content_hash: str,
        *,
        refresh_seen: bool = True,
    ) -> bool:
        """내용이 바뀐 것으로 보이는 `existing`을 다음 버전으로 교체하는 시도 — `_id`와
        `content_hash`가 우리가 방금 읽은 값 그대로일 때만 성공한다(낙관적 동시성 제어). 다른
        프로세스가 그 사이 먼저 갱신했으면 이 조건이 더 이상 안 맞아 매치 0건으로 실패하고,
        False를 반환한다(호출부가 최신 상태를 다시 읽어 재시도)."""
        now = datetime.now(UTC)
        new_version = existing.get("version", 1) + 1
        # 새 항목에 없는 필드는 지운다. 남겨 두면 문서의 내용과 content_hash가 어긋나고, 지난 회차의
        # 값이 이번 회차의 값처럼 읽힌다.
        stale = {key: "" for key in existing if key not in item and key not in _META_FIELDS}
        update: dict = {
            "$set": {
                **item,
                "source_native_id": native_id,
                "content_hash": content_hash,
                "version": new_version,
                "raw_id": f"{self._source}:{native_id}:v{new_version}",
                "last_seen_at": now if refresh_seen else existing.get("last_seen_at"),
            }
        }
        if stale:
            update["$unset"] = stale
        claimed = self._collection.find_one_and_update(
            {"_id": existing["_id"], "content_hash": existing.get("content_hash")},
            update,
        )
        if claimed is None:
            return False
        self._archive_version(claimed, superseded_at=now)
        return True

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

    def detail_candidates(self, *, after: str, limit: int) -> list[dict]:
        """본문 보충 후보를 원본 ID 순으로 읽는다. 마감 공고도 포함한다."""
        return list(
            self._collection.find({"source_native_id": {"$gt": after}})
            .sort("source_native_id", 1)
            .limit(limit)
        )

    def fill_missing_details(
        self, native_id: str, patch: dict, *, expected_images: list[str] | None = None
    ) -> dict:
        """빈 상세 필드만 보충하고 raw 이력·해시를 갱신한다. 수집 시각과 동시 수집 값은 보존한다."""
        if set(patch) & _META_FIELDS or "source" in patch:
            raise ValueError("상세 보충에 저장 메타 필드를 쓸 수 없다")
        for _ in range(self._MAX_VERSION_TRANSITION_RETRIES):
            existing = self.find_by_native_id(native_id)
            if existing is None:
                raise RuntimeError("보충할 원본이 사라졌다")
            item = {k: v for k, v in existing.items() if k not in _META_FIELDS}
            if expected_images is not None and existing.get("body_image_urls") != expected_images:
                raise ValueError("인식 중 원본 이미지가 변경됨")
            additions = {
                k: v
                for k, v in patch.items()
                if (
                    not item.get(k)
                    or (k == "period_status" and item.get(k) == "unknown")
                    or (k == "period_basis" and item.get(k) == "no_period_data")
                )
                and v not in (None, "", [], {})
            }
            if not additions:
                return existing
            item.update(additions)
            if self._claim_version_transition(
                item, existing, native_id, self._content_hash(item), refresh_seen=False
            ):
                return {**item, "source_native_id": native_id}
        raise RuntimeError("상세 보충 중 원본 갱신 경합")

    def application_url_candidates(
        self, *, today: str, include_expired: bool, after: str, limit: int
    ) -> list[dict]:
        """보충 대상 원본을 ID 순으로 읽는다. 저장된 URL은 공통 문서 복구에도 쓴다."""
        query: dict = {"source_native_id": {"$gt": after}}
        if not include_expired:
            query["$or"] = [
                {"deadline": {"$gte": today}},
                {"deadline": {"$in": [None, ""]}},
            ]
        return list(self._collection.find(query).sort("source_native_id", 1).limit(limit))

    def fill_application_url(self, native_id: str, url: str | None) -> dict:
        """미확인 필드만 채운다. 원본 이력·해시를 갱신하고 전체 수집 시각은 보존한다.

        null은 확인된 '홈페이지 지원 없음'이다. 이미 확인된 값은 동시 수집 값까지 보존한다.
        """
        for _ in range(self._MAX_VERSION_TRANSITION_RETRIES):
            existing = self.find_by_native_id(native_id)
            if existing is None:
                raise RuntimeError("보충할 원본이 사라졌다")
            if "application_url" in existing and existing["application_url"] != "":
                return existing
            item = {key: value for key, value in existing.items() if key not in _META_FIELDS}
            item["application_url"] = url
            if self._claim_version_transition(
                item, existing, native_id, self._content_hash(item), refresh_seen=False
            ):
                return item
        raise RuntimeError("지원 URL 보충 중 원본 갱신 경합")

    def find_versions_by_native_id(self, native_id: str) -> list[dict]:
        """`native_id` 하나의 과거(교체된) 버전 전체를 오래된 순으로 반환한다 — 현재 최신 버전은
        여기 없다(`find_by_native_id()`로 따로 조회, 위 `_archive_version()` 설계 참고)."""
        return list(
            self._versions_collection.find({"source_native_id": native_id}).sort("version", 1)
        )

    def list_versions(self, native_id: str) -> list[dict]:
        """`find_versions_by_native_id()`의 얇은 별칭 — 롤백 API가 "버전 이력 목록"이라는
        의도를 코드에서 그대로 읽히게 하기 위한 이름. 과거 버전만 반환한다(현재 버전은
        `find_by_native_id()`로 별도 조회, `list_raw_items`/`get_raw_item`와 동일한 원칙)."""
        return self.find_versions_by_native_id(native_id)

    def has_version(self, native_id: str, version: int) -> bool:
        """`native_id`의 과거 버전 이력(`raw_<source>_versions`)에 `version`이 존재하는지 확인한다
        (현재 최신 버전은 이 컬렉션에 없으므로 대상에 포함되지 않음 — `restore_version()`이 되돌릴
        수 있는 대상과 동일한 범위). `RawService.restore_version()`이 "native_id 자체가 없음"과
        "native_id는 있지만 그 version이 없음"을 구분해 서로 다른 404 메시지를 내려줄 수 있게
        하기 위한 조회다."""
        return (
            self._versions_collection.find_one({"source_native_id": native_id, "version": version})
            is not None
        )

    def restore_version(self, native_id: str, version: int) -> bool:
        """`native_id`를 과거 `version`의 내용으로 되돌린다(롤백).

        **가역성 원칙(이 저장소 전체에서 반복되는 설계)**: 복원은 데이터를 지우는 게 아니라
        "과거 내용으로 새 버전을 만드는" 것이다. 되돌리기 전에 현재(최신) 문서를 먼저
        `_archive_version()`으로 이력에 보관해 두므로, 복원의 복원도 항상 가능하다 —
        `find_versions_by_native_id()`로 조회하면 방금 되돌리기 전 상태도 그대로 남아 있다.

        되돌아간 새 버전 번호는 "복원 전 최신 버전 + 1"이다(버전 번호는 항상 단조 증가 —
        `_claim_version_transition()`과 동일한 원칙, 버전 번호만 보고도 시간 순서를 알 수 있게
        유지). `content_hash`/`raw_id`도 되돌아간 내용 기준으로 다시 계산한다 — 원문
        content_hash가 실제로 바뀌므로, 다음 정제 배치 실행 시 src/core/services/refinement/versioning.py의
        `refined_from_content_hash` 비교 로직이 재추출 대상으로 자동 감지한다(정제 결과는 이
        메서드가 직접 건드리지 않는다).

        **동시성**: 사람이 관리자 화면에서 명시적으로 트리거하는 드문 액션이라
        `_claim_version_transition()`처럼 재시도 루프를 두지 않는다 — 그 사이 다른 프로세스가
        먼저 버전을 바꿨으면(낙관적 잠금 실패) 단순히 False를 반환하고, 호출부(API)가 재시도
        여부를 판단하게 한다.

        `version`에 해당하는 과거 버전이 없으면(예: 존재하지 않는 native_id, 또는 그 native_id에
        없는 버전 번호) False를 반환한다."""
        target = self._versions_collection.find_one(
            {"source_native_id": native_id, "version": version}
        )
        if target is None:
            return False

        current = self._collection.find_one({"source_native_id": native_id})
        if current is None:
            return False

        now = datetime.now(UTC)
        new_version = current.get("version", 1) + 1
        restored_content = {
            k: v
            for k, v in target.items()
            if k
            not in {
                "_id",
                "source_native_id",
                "content_hash",
                "version",
                "raw_id",
                "superseded_at",
            }
        }
        restored_content_hash = self._content_hash(restored_content)

        claimed = self._collection.find_one_and_update(
            {"_id": current["_id"], "content_hash": current.get("content_hash")},
            {
                "$set": {
                    **restored_content,
                    "source_native_id": native_id,
                    "content_hash": restored_content_hash,
                    "version": new_version,
                    "raw_id": f"{self._source}:{native_id}:v{new_version}",
                    "last_seen_at": now,
                }
            },
        )
        if claimed is None:
            return False
        self._archive_version(claimed, superseded_at=now)
        return True

    def upsert_many(self, items: list[dict]) -> int:
        """여러 건을 upsert하고 처리 건수를 반환한다.

        내용이 같은 항목은 묶음으로 읽고 한 번에 쓴다. 전체 목록을 매번 받는 소스는 수천 건 중
        대부분이 그대로인데, 건마다 왕복하면 그 왕복만으로 작업 제한 시간을 넘긴다. 새 항목과 바뀐
        항목은 버전 이력과 경합 처리가 필요하므로 `upsert_one()`을 거친다."""
        for start in range(0, len(items), _BATCH_SIZE):
            batch = {self._native_id(item): item for item in items[start : start + _BATCH_SIZE]}
            stored = {
                doc["source_native_id"]: doc
                for doc in self._collection.find({"source_native_id": {"$in": list(batch)}})
            }
            now = datetime.now(UTC)
            seen = []
            for native_id, item in batch.items():
                existing = stored.get(native_id)
                if existing is not None and self._unchanged(existing, self._content_hash(item)):
                    seen.append(
                        UpdateOne({"_id": existing["_id"]}, self._seen_update(item, existing, now))
                    )
                else:
                    self.upsert_one(item)
            if seen:
                self._collection.bulk_write(seen, ordered=False)
        return len(items)

    def content_hashes(self, native_ids: list[str]) -> dict[str, str]:
        """원본 ID → 저장된 `content_hash`."""
        cursor = self._collection.find(
            {"source_native_id": {"$in": native_ids}}, {"source_native_id": 1, "content_hash": 1}
        )
        return {doc["source_native_id"]: str(doc.get("content_hash", "")) for doc in cursor}

    def find_many(self, *, skip: int = 0, limit: int = 50) -> tuple[list[dict], int]:
        total = self._collection.count_documents({})
        cursor = self._collection.find({}).sort("last_seen_at", -1).skip(skip).limit(limit)
        return list(cursor), total

    def field_by_native_id(self, field: str) -> dict:
        """원본 ID → `field` 값. 값이 없는 문서는 빠진다."""
        cursor = self._collection.find({field: {"$ne": None}}, {"source_native_id": 1, field: 1})
        return {doc["source_native_id"]: doc[field] for doc in cursor}

    def native_ids_missing(self, field: str) -> list[str]:
        """`field`가 없거나 비어 있는 문서의 원본 ID — 뒤늦게 필드를 채울 때 대상 목록이다."""
        cursor = self._collection.find(
            {"$or": [{field: {"$exists": False}}, {field: None}]}, {"source_native_id": 1}
        ).sort("source_native_id", 1)
        return [doc["source_native_id"] for doc in cursor]

    def set_field(self, native_id: str, field: str, value: object) -> bool:
        """문서 하나의 한 필드만 쓴다. 실제로 바뀌었는지를 돌려준다.

        **버전 이력을 남기지 않는다.** 이력은 "원본이 바뀌었다"를 뜻하는 자리이고, 여기서 하는
        일은 원본이 바뀐 것이 아니라 **처음부터 받아야 했던 값을 뒤늦게 채우는 것**이다. 이력에
        섞으면 원본 변경 이력을 읽는 쪽이 사이트의 변화와 우리의 보충을 가릴 수 없다.
        """
        result = self._collection.update_one(
            {"source_native_id": native_id}, {"$set": {field: value}}
        )
        return result.modified_count == 1

    def find_by_native_ids(self, ids: list[str]) -> dict[str, dict]:
        rows = self._collection.find({"source_native_id": {"$in": ids}})
        return {row["source_native_id"]: row for row in rows}

    def find_by_native_id(self, native_id: str, *, session=None) -> dict | None:
        return self._collection.find_one({"source_native_id": native_id}, session=session)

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
