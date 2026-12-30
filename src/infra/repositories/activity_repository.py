"""
ActivityRepository — `common_activities` 컬렉션에 대한 유일한 데이터 접근 지점.

AI_INDEX_EVENTS_ENABLED이면 공고 쓰기·정제·공개 상태·병합·삭제와 검색 변경 outbox를
같은 MongoDB 트랜잭션으로 기록한다. 복제 세트가 필요하며 임베딩 API는 여기서 호출하지 않는다.

역할/범위: 서비스 계층과 라우터, 정제 배치는 pymongo 문법을 몰라도 되고 이 클래스의 메서드
시그니처(파이썬 값 in/out)만 알면 된다. 이 파일 자체는 얇은 진입점이다 — 쓰기(upsert/단건 조회/
공개 상태 수동 지정)만 직접 수행하고, 나머지는 책임별 컴포넌트에 위임한다:

| 위임 대상 | 책임 |
|---|---|
| `activity_query_builder.py` | 필터·키워드 쿼리 dict 조립(DB 접근 없음) |
| `activity_search_repository.py` | 목록·키워드·커서 조회 실행 |
| `activity_dto_mapper.py` | 문서 → `CommonActivity` 변환 |
| `activity_refinement_writer.py` | 정제 결과 쓰기(`apply_*`) |
| `activity_merge_repository.py` | 병합/원복 그래프 |

호출자가 보는 인터페이스는 이 클래스 하나로 유지한다 — 내부를 어떻게 쪼개든
`src/core/ports/activity_repository.py`의 Protocol과 정제 배치가 쓰는 메서드 이름·시그니처는
바뀌지 않는다.

`src/api/repositories/`가 아니라 `src/infra/repositories/`에 두는 이유: FastAPI 서비스뿐 아니라
`scripts/run_collectors.py`도 이 클래스로 upsert한다(RawRepository와 동일한 이유 —
`docs/mongodb-schema.md` "RawRepository" 절 참고). `scripts/run_collectors.py`가 `src.api`를
import하면 계층 경계가 흐려지므로, API 외부에서도 쓰이는 리포지토리는 여기에 둔다.

중복 방지: `upsert_one()`이 (source, source_native_id) 복합키로 update_one(..., upsert=True)를
수행한다. DB 레벨 유니크 인덱스(`src/infra/db.py`의 `ensure_indexes`)와 이 upsert 로직이
이중으로 중복을 막는다.
"""

from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from hashlib import sha256
from itertools import islice
from zoneinfo import ZoneInfo

from bson import ObjectId, decode, encode
from pymongo.database import Database

from src.core.services.collection.activity_fields import activity_fields
from src.core.services.collection.schema_mapping import SOURCE_NORMALIZERS, jobkorea_summary
from src.core.services.collection.structured_fields import ELIGIBILITY_FIELDS, EXTRACTED_FIELDS
from src.core.services.collection.taxonomy import RAW_FIELDS, classify
from src.core.services.collection.titles import tidy_title
from src.core.services.refinement.category_fallback import CategoryFallback, reuse_fallback
from src.core.services.search_policy import document_version, is_closed
from src.core.types.persistence.common_activity import (
    ApplicationInfo,
    BenefitItem,
    CommonActivity,
    EligibilityRule,
    OrganizationInfo,
)
from src.core.types.persistence.repost_subject import RepostSubject
from src.core.types.persistence.schema_versions import (
    CURRENT_PROCESSING_VERSION,
    CURRENT_SCHEMA_VERSION,
)
from src.infra.activity_cache import invalidate
from src.infra.repositories.activity_dto_mapper import to_dto
from src.infra.repositories.activity_merge_repository import ActivityMergeRepository
from src.infra.repositories.activity_query_builder import build_filter_query, build_regex_query
from src.infra.repositories.activity_refinement_writer import ActivityRefinementWriter
from src.infra.repositories.activity_search_repository import ActivitySearchRepository
from src.infra.repositories.raw_repository import RawRepository
from src.infra.repositories.search_event_repository import SearchEventRepository
from src.shared.config import get_settings

#: 본문이 실제로 있으면 "원문이 사라졌다"는 점검 결과를 지우는 소스.
_REVIVED_BY_COLLECTION = ("linkareer", "linkareer_activity", "allcon")

#: 한 번에 읽고 비교하는 문서 수.
_BATCH_SIZE = 200


def _fill_sub_categories(item: dict, result: dict, fallback: CategoryFallback | None) -> str:
    """세부 분류를 규칙·지난 AI 답·새 AI 답 순서로 채우고, 무엇이 채웠는지 돌려준다."""
    if result["sub_categories"]:
        return "rule"
    if reuse_fallback(item, result, item.get("_category_ai")):
        return "cached"
    if fallback and fallback.fill(item, result):
        return "ai"
    return "without_sub"


class ActivityRepository:
    def __init__(self, db: Database):
        self._db = db
        self._collection = db["common_activities"]
        self._search = ActivitySearchRepository(self._collection)
        self._refinement = ActivityRefinementWriter(self._collection)
        self._merge = ActivityMergeRepository(self._collection)

    # ── 쓰기(수집 파이프라인) ────────────────────────────────────────────

    def upsert_one(self, activity: dict, *, manual: bool = False) -> str:
        """(source, source_native_id) 기준으로 upsert. 반환값은 문서의 _id(문자열).

        신규 문서면 first_collected_at을 지금 시각으로 채우고, 기존 문서면 그대로 두고 last_seen_at만
        갱신한다 — "언제 처음 발견했는지"는 재수집돼도 덮어쓰지 않는다(감사 추적 목적).
        """

        def write(session=None):
            activity_id = self._upsert_one(activity, session=session)
            if manual:
                invalidate(self._db, session=session)
            return activity_id

        if get_settings().ai_index_events_enabled:
            with self._db.client.start_session() as session:
                return session.with_transaction(write)
        return write()

    @staticmethod
    def _search_fingerprint(document: dict, raw_hash: str) -> str:
        """검색 색인이 이 문서를 다시 볼지 정하는 서명. 원문의 해시를 함께 담는다."""
        return document_version(document) + ":" + raw_hash

    def _emit_search_event(self, document: dict, *, session=None) -> None:
        raw = RawRepository(self._db, document["source"], ensure_indexes=False).find_by_native_id(
            document["source_native_id"], session=session
        )
        fingerprint = self._search_fingerprint(document, str((raw or {}).get("content_hash", "")))
        SearchEventRepository(self._db).emit(str(document["_id"]), fingerprint, session=session)

    def vector_targets(self, today: date) -> dict[str, str]:
        """검색 재조회와 같은 공개 조건으로 마감되지 않은 원장 ID와 출처를 읽는다."""
        query = {
            "merged_into": None,
            "source_unavailable": {"$ne": True},
            "$or": [{"publish_status": "PUBLISHED"}, {"publish_status": {"$exists": False}}],
        }
        fields = {"source": 1, "period_end": 1, "period_status": 1, "status": 1}
        return {
            str(d["_id"]): d["source"]
            for d in self._collection.find(query, fields)
            if not is_closed(d, today)
        }

    def save_vector_coverage(self, snapshot: dict) -> None:
        self._db["vector_coverage"].replace_one({"_id": "latest"}, snapshot, upsert=True)

    def enqueue_untracked(self, ids: list[str], today: date) -> int:
        """복제 세트에서만 색인과 작업이 모두 없는 공개 공고의 누락 이벤트를 등록한다."""
        if (
            not ids
            or self._db.client.topology_description.topology_type_name != "ReplicaSetWithPrimary"
        ):
            return 0
        query = {
            "_id": {"$in": [ObjectId(i) for i in ids if ObjectId.is_valid(i)]},
            "merged_into": None,
            "source_unavailable": {"$ne": True},
            "$or": [{"publish_status": "PUBLISHED"}, {"publish_status": {"$exists": False}}],
        }
        fields = {"category": 1, "status": 1, "period_status": 1, "period_end": 1}
        docs = [d for d in self._collection.find(query, fields) if not is_closed(d, today)]
        known = SearchEventRepository(self._db).fingerprints([str(d["_id"]) for d in docs])
        docs = [d for d in docs if str(d["_id"]) not in known]
        docs.sort(key=lambda d: (d.get("category") in ("contest", "activity"), d["_id"]))
        count = 0
        for doc in docs[-25:]:
            with self._db.client.start_session() as session:
                count += session.with_transaction(
                    partial(self._recover_event, doc["_id"], {**query, **doc})
                )
        return count

    def recover_missing_events(self, today: str) -> int:
        """원장 1000건씩 순회하며 활성 공고의 누락 이벤트를 최대 25건 복구한다."""
        state = self._db["search_sync_recovery"]
        checkpoint = state.find_one({"_id": "cursor"}) or {}
        query = {"_id": {"$gt": checkpoint["last"]}} if checkpoint.get("last") else {}
        active = {
            "merged_into": None,
            "source_unavailable": {"$ne": True},
            "$or": [{"period_end": {"$gte": today}}, {"period_end": {"$in": [None, ""]}}],
        }
        ids = [
            row["_id"]
            for row in self._collection.find({**query, **active}, {"_id": 1})
            .sort("_id", 1)
            .limit(1000)
        ]
        events = SearchEventRepository(self._db)
        known = events.fingerprints(list(map(str, ids)))
        recovered = 0
        last = None
        for key in ids:
            last = key
            if str(key) in known:
                continue
            with self._db.client.start_session() as session:
                recovered += session.with_transaction(partial(self._recover_event, key, active))
            if recovered >= 25:
                break
        state.replace_one(
            {"_id": "cursor"},
            {"last": last if len(ids) == 1000 or recovered >= 25 else None},
            upsert=True,
        )
        return recovered

    def _recover_event(self, key, active: dict, session) -> int:
        """동시 수집이 먼저 등록한 이벤트는 보존한다."""
        doc = self._collection.find_one({"_id": key, **active}, session=session)
        if not doc or self._db["search_sync_events"].find_one({"_id": str(key)}, session=session):
            return 0
        self._emit_search_event(doc, session=session)
        return 1

    def _without_refined_fields(self, activity: dict, identity: dict, *, session=None) -> dict:
        """정제가 채운 필드를 수집 값에서 뺀다. 재수집은 하루에도 여러 번 실행되므로, 빼지 않으면
        정제 결과가 다음 회차에 규칙 값으로 바뀐다."""
        refined = self._collection.find_one(
            identity,
            {
                "refined_at": 1,
                "eligibility_classified_at": 1,
                "_category_ai": 1,
                "_poster_review": 1,
            },
            session=session,
        )
        return self._drop_refined(activity, refined)

    @staticmethod
    def poster_signature(activity: dict) -> str | None:
        """재수집한 제목과 판독 원문이 같을 때만 교정본을 재사용한다."""
        description = (activity.get("collected_content") or {}).get("description")
        if not description or not activity.get("title"):
            return None
        return sha256(
            encode({"title": tidy_title(activity["title"]), "body": description})
        ).hexdigest()

    @staticmethod
    def _drop_refined(activity: dict, refined: dict | None) -> dict:
        activity = dict(activity)
        review = (refined or {}).get("_poster_review")
        if (
            review
            and review.get("signature")
            and not (refined or {}).get("refined_at")
            and review["signature"] == ActivityRepository.poster_signature(activity)
        ):
            activity["summary"] = review["summary"]
            activity["collected_content"] = {
                **activity["collected_content"],
                "description": review["description"],
            }
        if "main_category" not in activity:
            activity.update(classify(activity))
        activity.pop("_category_ai", None)
        reuse_fallback(activity, activity, (refined or {}).get("_category_ai"))
        protected: set[str] = set()
        if refined and refined.get("refined_at"):
            protected.update(EXTRACTED_FIELDS)
        if refined and refined.get("eligibility_classified_at"):
            protected.update(ELIGIBILITY_FIELDS)
        return {key: value for key, value in activity.items() if key not in protected}

    @staticmethod
    def _stored_fields(activity: dict) -> dict:
        """수집이 문서에 확정하는 값. 마지막 확인 시각은 쓸 때마다 달라지므로 따로 쓴다."""
        # opportunity_id는 항상 서버가 source+source_native_id로 재계산한다 — 정규화 단계가 이미
        # 같은 값을 채워 보내지만, 클라이언트가 직접 이 값을 실어 보내는 경우까지 대비해 여기서
        # 한 번 더 확정한다(`src/api/schemas/activity.py`의 ActivityRead.opportunity_id 설명 참고).
        tidied = {"title": tidy_title(activity["title"])} if "title" in activity else {}
        return {
            **activity,
            **tidied,
            "opportunity_id": f"{activity['source']}:{activity['source_native_id']}",
            # 스키마/처리 버전은 신규·재수집 upsert 모두 항상 현재 값으로 덮어쓴다
            # (opportunity_id와 동일한 "서버가 매번 재확정" 패턴) — "필수 저장"을 문서
            # 하나하나가 아니라 쓰기 경로 자체가 보장한다.
            "schema_version": CURRENT_SCHEMA_VERSION,
            "processing_version": CURRENT_PROCESSING_VERSION,
        }

    def _upsert_one(self, activity: dict, *, session=None) -> str:
        now = datetime.now(UTC)
        identity = {"source": activity["source"], "source_native_id": activity["source_native_id"]}
        activity = self._without_refined_fields(activity, identity, session=session)
        unset = (
            {"source_check": "", "source_unavailable": ""}
            if self._clears_source_check(activity)
            else {}
        )
        if "_category_ai" not in activity:
            unset["_category_ai"] = ""
        result = self._collection.find_one_and_update(
            identity,
            {
                "$set": {**self._stored_fields(activity), "last_seen_at": now},
                "$setOnInsert": {"first_collected_at": now},
                **({"$unset": unset} if unset else {}),
            },
            upsert=True,
            return_document=True,
            session=session,
        )
        assert result is not None  # upsert=True + return_document=True는 항상 문서를 반환한다
        if get_settings().ai_index_events_enabled:
            self._emit_search_event(result, session=session)
        return str(result["_id"])

    def upsert_many(self, activities: list[dict]) -> int:
        """여러 건을 upsert하고 처리 건수를 반환한다.

        다시 써도 결과가 같은 문서는 묶음으로 읽어 가려내고 마지막 확인 시각만 한 번에 쓴다. 건마다
        트랜잭션을 열면 왕복이 여섯 번이 넘어, 전체 목록을 매번 받는 소스가 작업 제한 시간을 넘긴다.
        나머지는 검색 변경 기록과 함께 `upsert_one()`이 쓴다.
        """
        for start in range(0, len(activities), _BATCH_SIZE):
            batch = activities[start : start + _BATCH_SIZE]
            settled = self._settled(batch)
            for activity in batch:
                if (activity["source"], activity["source_native_id"]) not in settled:
                    self.upsert_one(activity)
            if settled:
                self._collection.update_many(
                    {"_id": {"$in": list(settled.values())}},
                    {"$set": {"last_seen_at": datetime.now(UTC)}},
                )
        return len(activities)

    @staticmethod
    def _clears_source_check(activity: dict) -> bool:
        return activity["source"] in _REVIVED_BY_COLLECTION and bool(activity.get("detail_url"))

    def _settled(self, batch: list[dict]) -> dict[tuple[str, str], ObjectId]:
        """다시 써도 문서와 검색 변경 기록이 달라지지 않는 공고 → 문서 `_id`."""
        by_source: dict[str, list[str]] = {}
        for activity in batch:
            by_source.setdefault(activity["source"], []).append(activity["source_native_id"])
        stored: dict[tuple[str, str], dict] = {}
        raw_hashes: dict[tuple[str, str], str] = {}
        events_enabled = get_settings().ai_index_events_enabled
        for source, native_ids in by_source.items():
            for doc in self._collection.find(
                {"source": source, "source_native_id": {"$in": native_ids}}
            ):
                stored[source, doc["source_native_id"]] = doc
            if events_enabled:
                raw = RawRepository(self._db, source, ensure_indexes=False)
                for native_id, value in raw.content_hashes(native_ids).items():
                    raw_hashes[source, native_id] = value

        same: dict[tuple[str, str], dict] = {}
        for activity in batch:
            key = (activity["source"], activity["source_native_id"])
            doc = stored.get(key)
            if doc is None or (
                self._clears_source_check(activity)
                and ("source_check" in doc or "source_unavailable" in doc)
            ):
                continue
            wanted = self._stored_fields(self._drop_refined(activity, doc))
            current = {field: doc[field] for field in wanted if field in doc}
            # 저장소가 바꾸는 표현(시각의 자릿수와 시간대)까지 맞춘 뒤 비교한다.
            if decode(encode(wanted)) == decode(encode(current)):
                same[key] = doc
        if events_enabled and same:
            recorded = SearchEventRepository(self._db).fingerprints(
                [str(doc["_id"]) for doc in same.values()]
            )
            same = {
                key: doc
                for key, doc in same.items()
                if recorded.get(str(doc["_id"]))
                == self._search_fingerprint(doc, raw_hashes.get(key, ""))
            }
        return {key: doc["_id"] for key, doc in same.items()}

    def availability_candidates(self, source: str, today: str, now: int) -> list[dict]:
        """유효 기간 안에서 지난 확인이 오래된 공고부터 순환한다. 재확인과 복구 몫을 따로 둔다."""
        base = {
            "source": source,
            "merged_into": None,
            "$or": [{"period_end": {"$gte": today}}, {"period_end": {"$in": [None, ""]}}],
        }
        projection = {
            "source": 1,
            "source_native_id": 1,
            "last_seen_at": 1,
            "source_check": 1,
            "source_unavailable": 1,
        }

        def pick(extra: dict, size: int) -> list[dict]:
            return list(
                self._collection.find({**base, **extra}, projection)
                .sort([("source_check.at", 1), ("_id", 1)])
                .limit(size)
            )

        visible = {"source_unavailable": {"$ne": True}}
        pending = pick(
            {
                **visible,
                "source_check.signal": {"$in": ["gone", "home", "deleted"]},
                "source_check.at": {"$lte": now - 600},
            },
            15,
        )
        fresh = pick({**visible, "source_check.signal": {"$nin": ["gone", "home", "deleted"]}}, 20)
        hidden = pick({"source_unavailable": True}, 10)
        return pending + fresh + hidden

    def record_availability(self, snapshot: dict, signal: str, now: int) -> str:
        """직전 판정·수집 시각이 동일한 경우에만 반영하고, 노출 변경과 검색 이벤트를 함께 저장한다."""
        old = snapshot.get("source_check") or {}
        if now <= old.get("at", 0):
            return "stale"
        hidden = bool(snapshot.get("source_unavailable"))
        before = hidden
        if signal == "live":
            hidden = False
        elif signal in ("gone", "home", "deleted"):
            if old.get("signal") == signal:
                gap = now - old["at"]
                if gap < 600:
                    return "early"
                if gap <= 3 * 86400:
                    hidden = True
        else:
            signal = "unknown"
        query = {
            "_id": snapshot["_id"],
            "last_seen_at": snapshot.get("last_seen_at"),
            "source_check": snapshot.get("source_check"),
            "source_unavailable": snapshot.get("source_unavailable"),
        }
        patch: dict = {"$set": {"source_check": {"signal": signal, "at": now}}}
        if hidden:
            patch["$set"]["source_unavailable"] = True
        elif before:
            patch["$unset"] = {"source_unavailable": ""}
        emit = before != hidden and get_settings().ai_index_events_enabled

        def write(session=None):
            doc = self._collection.find_one_and_update(
                query, patch, session=session, return_document=True
            )
            if not doc:
                return "stale"
            if emit:
                self._emit_search_event(doc, session=session)
            if before == hidden:
                return "checked"
            invalidate(self._db, session=session)
            return "hidden" if hidden else "restored"

        if emit:
            with self._db.client.start_session() as session:
                return session.with_transaction(write)
        return write()

    def backfill_activity_fields(
        self, source: str, *, after: str, limit: int, dry_run: bool
    ) -> dict:
        """저장된 공개 원문으로 누락된 활동 조건만 보충한다. 원문 변경 경합은 덮어쓰지 않는다."""
        query: dict = {"collected_content": {"$type": "object"}, "source_native_id": {"$gt": after}}
        if source != "all":
            query["source"] = source
        elif after:
            raise ValueError("전체 소스에는 단일 소스 커서를 쓸 수 없습니다.")
        counts: Counter[str] = Counter()
        cursor = (
            self._collection.find(query, {"collected_content": 1, "source_native_id": 1})
            # 소스와 원본 ID의 복합 유니크 인덱스 순서로 읽어 본문 전체 정렬을 피한다.
            .sort([("source", 1), ("source_native_id", 1)])
            .limit(limit)
            # 건별 색인 이벤트를 기록하는 동안 서버 커서가 만료되지 않도록 작게 읽는다.
            .batch_size(50)
        )
        last = after
        for row in cursor:
            last = row["source_native_id"]
            counts["scanned"] += 1
            content = row["collected_content"]
            patch = {
                f"collected_content.{k}": v
                for k, v in activity_fields(content).items()
                if not content.get(k)
            }
            if not patch:
                continue
            if not dry_run and not self._save_activity_fields(row, patch):
                counts["conflict"] += 1
                continue
            counts["would_fill" if dry_run else "filled"] += 1
            for key in patch:
                counts[key.split(".")[-1]] += 1
        return {**counts, "after": last if source != "all" else None, "dry_run": dry_run}

    def _save_activity_fields(self, row: dict, patch: dict) -> bool:
        def update(session=None):
            doc = self._collection.find_one_and_update(
                {"_id": row["_id"], "collected_content": row["collected_content"]},
                {"$set": patch},
                return_document=True,
                session=session,
            )
            if doc and get_settings().ai_index_events_enabled:
                self._emit_search_event(doc, session=session)
            if doc:
                invalidate(self._db, session=session)
            return doc is not None

        if get_settings().ai_index_events_enabled:
            with self._db.client.start_session() as session:
                return session.with_transaction(update)
        return update()

    def poster_candidates(self, sources: tuple[str, ...]):
        """이미 검토하거나 정제한 공고는 수정 대상이 아니다."""
        return self._collection.find(
            {
                "source": {"$in": list(sources)},
                "refined_at": None,
                "collected_content.description": {"$type": "string"},
            },
            {
                "source": 1,
                "source_native_id": 1,
                "title": 1,
                "collected_content.description": 1,
                "summary": 1,
                "organization.name": 1,
                "_poster_review": 1,
            },
        )

    def apply_poster_review(self, doc: dict, description: str) -> bool:
        """같은 원문과 요약에만 교정본을 붙이고 검색 이벤트를 함께 남긴다."""
        before = doc["collected_content"]["description"]
        signature = self.poster_signature(doc)
        prior = doc.get("_poster_review") or {}
        if (
            not signature
            or not description.strip()
            or description == before
            or before == prior.get("description")
            or signature == prior.get("signature")
        ):
            return False
        summary = doc.get("summary")
        if (
            not summary
            or summary == before
            or (
                doc["source"] == "jobkorea"
                and summary == (doc.get("organization") or {}).get("name")
            )
        ):
            summary = (
                jobkorea_summary(doc["title"], description)
                if doc["source"] == "jobkorea"
                else description
            )
        elif doc["source"] == "jobkorea" and summary == jobkorea_summary(doc["title"], before):
            summary = jobkorea_summary(doc["title"], description)

        def save(session=None):
            updated = self._collection.find_one_and_update(
                {
                    "_id": doc["_id"],
                    "source": doc["source"],
                    "source_native_id": doc["source_native_id"],
                    "title": doc["title"],
                    "collected_content.description": before,
                    "summary": doc.get("summary"),
                    "_poster_review": doc.get("_poster_review"),
                    "refined_at": None,
                },
                {
                    "$set": {
                        "collected_content.description": description,
                        "summary": summary,
                        "_poster_review": {
                            "signature": signature,
                            "description": description,
                            "summary": summary,
                        },
                    }
                },
                return_document=True,
                session=session,
            )
            if updated is None:
                return False
            if get_settings().ai_index_events_enabled:
                self._emit_search_event(updated, session=session)
            invalidate(self._db, session=session)
            return True

        if get_settings().ai_index_events_enabled:
            with self._db.client.start_session() as session:
                return session.with_transaction(save)
        return save()

    def missing_poster_content(self, source: str, since: datetime) -> list[str]:
        """최근 상세 본문 또는 요약이 없는 공고를 가져온다."""
        query = {
            "source": source,
            "last_seen_at": {"$gte": since},
            "$or": [
                {"collected_content.description": {"$in": [None, ""]}},
                {"summary": {"$in": [None, ""]}},
                {"summary": {"$regex": "^채용 목록 기준 · "}},
                *(
                    [
                        {
                            "$expr": {
                                "$eq": [
                                    {"$ifNull": ["$summary", None]},
                                    {"$ifNull": ["$organization.name", None]},
                                ]
                            },
                            "organization.name": {"$type": "string"},
                        }
                    ]
                    if source == "jobkorea"
                    else []
                ),
            ],
        }
        return [
            row["source_native_id"]
            for row in self._collection.find(query, {"source_native_id": 1}).sort(
                "last_seen_at", -1
            )
        ]

    def fill_collected_content(
        self, source: str, native_id: str, content: dict | None, period: dict, *, dry_run: bool
    ) -> str:
        """빈 수집 본문·포스터 요약과 미상 기간을 보충한다. AI 결과와 수집 시각은 보존한다."""
        if get_settings().ai_index_events_enabled and not dry_run:
            with self._db.client.start_session() as session:
                return session.with_transaction(
                    lambda tx: self._fill_collected_content(
                        source, native_id, content, period, session=tx
                    )
                )
        return self._fill_collected_content(source, native_id, content, period, dry_run=dry_run)

    def _fill_collected_content(
        self,
        source: str,
        native_id: str,
        content: dict | None,
        period: dict,
        *,
        dry_run: bool = False,
        session=None,
    ) -> str:
        identity = {"source": source, "source_native_id": native_id}
        doc = self._collection.find_one(identity, session=session)
        if doc is None:
            return "common_missing"
        patch = {}
        if source in ("saramin", "jobkorea", "linkareer", "linkareer_activity", "allforyoung") and (
            not doc.get("summary")
            or (
                source == "jobkorea"
                and doc["summary"] == (doc.get("organization") or {}).get("name")
            )
            or (source == "saramin" and doc["summary"].startswith("채용 목록 기준 · "))
        ):
            description = (doc.get("collected_content") or {}).get("description") or (
                content or {}
            ).get("description")
            if description:
                patch["summary"] = (
                    jobkorea_summary(doc.get("title") or "", description)
                    if source == "jobkorea"
                    else description
                )
        if content and not doc.get("collected_content"):
            patch["collected_content"] = content
        elif (
            content
            and content.get("description")
            and not doc["collected_content"].get("description")
        ):
            patch["collected_content.description"] = content["description"]
        if doc.get("collected_content"):
            current = dict(doc["collected_content"])
            if "collected_content.description" in patch:
                current["description"] = patch["collected_content.description"]
            for key, value in activity_fields(current).items():
                if not current.get(key):
                    patch[f"collected_content.{key}"] = value
        if doc.get("period_status") == "unknown" and period.get("period_status") not in (
            None,
            "unknown",
        ):
            patch.update(
                {
                    k: period[k]
                    for k in ("period_status", "period_start", "period_end", "raw_period_text")
                    if k in period
                }
            )
        if not patch:
            return "unchanged"
        if dry_run:
            return "would_fill"
        result = self._collection.find_one_and_update(
            {
                **identity,
                **({"summary": doc.get("summary")} if "summary" in patch else {}),
                "collected_content": doc.get("collected_content"),
                "period_status": doc.get("period_status"),
                "last_seen_at": doc.get("last_seen_at"),
            },
            {"$set": patch},
            return_document=True,
            session=session,
        )
        if result is None:
            return "conflict"
        if get_settings().ai_index_events_enabled:
            self._emit_search_event(result, session=session)
        return "filled"

    def fill_structured_fields(self, normalized: dict, *, dry_run: bool) -> str:
        """기존 공통 문서의 빈 구조화 필드·요약·원문 주소를 채운다. 이미 있는 값과 수집 시각은
        바꾸지 않는다. 예외는 하나다 — 요약에 기관명이 들어간 문서는 본문 요약으로 바꾼다."""
        if get_settings().ai_index_events_enabled and not dry_run:
            with self._db.client.start_session() as session:
                return session.with_transaction(
                    lambda tx: self._fill_structured_fields(normalized, session=tx)
                )
        return self._fill_structured_fields(normalized, dry_run=dry_run)

    def _fill_structured_fields(
        self, normalized: dict, *, dry_run: bool = False, session=None
    ) -> str:
        identity = {
            "source": normalized["source"],
            "source_native_id": normalized["source_native_id"],
        }
        doc = self._collection.find_one(identity, session=session)
        if doc is None:
            return "common_missing"
        candidates = self._without_refined_fields(
            {
                field: normalized.get(field)
                for field in (*EXTRACTED_FIELDS, *ELIGIBILITY_FIELDS, "detail_url", "summary")
            },
            identity,
            session=session,
        )
        patch = {
            field: value for field, value in candidates.items() if value and not doc.get(field)
        }
        organization = (normalized.get("organization") or {}).get("name")
        if organization and doc.get("summary") == organization != normalized.get("summary"):
            patch["summary"] = normalized.get("summary")
        if not patch:
            return "unchanged"
        if dry_run:
            return "would_fill"
        result = self._collection.find_one_and_update(
            {**identity, **{field: doc.get(field) for field in patch}},
            {"$set": {**patch, "processing_version": CURRENT_PROCESSING_VERSION}},
            return_document=True,
            session=session,
        )
        if result is None:
            return "conflict"
        if get_settings().ai_index_events_enabled:
            self._emit_search_event(result, session=session)
        return "filled"

    def fill_application_url(self, source: str, native_id: str, url: str, *, dry_run: bool) -> str:
        """기존 공통 문서의 빈 URL만 채운다. 다른 필드·수집 시각은 보존한다."""
        if get_settings().ai_index_events_enabled and not dry_run:
            with self._db.client.start_session() as session:
                return session.with_transaction(
                    lambda tx: self._fill_application_url(source, native_id, url, session=tx)
                )
        return self._fill_application_url(source, native_id, url, dry_run=dry_run)

    def _fill_application_url(
        self, source: str, native_id: str, url: str, *, dry_run: bool = False, session=None
    ) -> str:
        identity = {"source": source, "source_native_id": native_id}
        doc = self._collection.find_one(identity, session=session)
        if doc is None:
            return "common_missing"
        if doc.get("application_url"):
            return "unchanged"
        if dry_run:
            return "would_fill"
        result = self._collection.find_one_and_update(
            {**identity, "application_url": {"$in": [None, ""]}},
            {"$set": {"application_url": url}},
            return_document=True,
            session=session,
        )
        if result is None:
            return "unchanged"
        if get_settings().ai_index_events_enabled:
            self._emit_search_event(result, session=session)
        return "filled"

    def fill_missing_summaries(
        self, source: str, summaries: dict[str, str], *, dry_run: bool = False
    ) -> int:
        """`summary`가 비어 있는 문서에만 값을 채우고 건수를 돌려준다. 다른 필드는 쓰지 않는다."""
        empty = {"source": source, "summary": {"$in": [None, ""]}}
        filled = 0
        for doc in self._collection.find(empty, {"source_native_id": 1}):
            summary = summaries.get(doc["source_native_id"])
            if not summary:
                continue
            filled += 1
            if not dry_run:
                self._collection.update_one({"_id": doc["_id"]}, {"$set": {"summary": summary}})
        return filled

    def move_detail_url_to_application_url(
        self,
        source: str,
        detail_url_for: Callable[[str], str | None],
        *,
        dry_run: bool = False,
    ) -> dict[str, int]:
        """원문 자리에 들어 있던 **신청 사이트 주소**를 신청 자리로 옮기고, 원문 자리에는
        정책번호로 만든 원문 주소를 둔다.

        왜 이 일이 필요한가: 청년센터 매핑이 `apply_url`(신청 사이트)을 원문 자리에 넣고
        있었다 — 그 값은 보통 다른 기관의 홈페이지여서 누르면 정책이 아니라 첫 화면이 열렸다.
        매핑을 고쳤지만 **이미 저장된 문서는 다음 수집에서 그 소재가 다시 올라올 때까지**
        옛 값을 들고 있다. 마감된 정책은 다시 올라오지 않으므로 여기서 옮긴다.

        옮기는 것이지 버리는 것이 아니다. 원문 자리의 옛 값은 신청 자리가 비어 있을 때만
        그 자리로 간다 — 이미 신청 주소가 있으면 그것이 더 정확한 값이므로 덮지 않는다.

        **같은 것을 두 번 돌려도 같은 결과다**: 원문 자리가 이미 만들어진 주소면 옮길 옛
        값이 없다고 보고 건너뛴다. 중간에 멈춰도 다시 돌리면 이어진다.
        """
        counts = {"scanned": 0, "moved": 0, "detail_filled": 0, "skipped": 0}
        fields = {"source_native_id": 1, "detail_url": 1, "application_url": 1}
        for doc in self._collection.find({"source": source}, fields):
            counts["scanned"] += 1
            native_id = str(doc.get("source_native_id") or "")
            wanted = detail_url_for(native_id)
            if not wanted:
                counts["skipped"] += 1
                continue
            old = doc.get("detail_url")
            changes: dict[str, object] = {}
            if old != wanted:
                changes["detail_url"] = wanted
                counts["detail_filled"] += 1
                if old and not doc.get("application_url"):
                    changes["application_url"] = old
                    counts["moved"] += 1
            if not changes:
                counts["skipped"] += 1
                continue
            if not dry_run:
                self._collection.update_one({"_id": doc["_id"]}, {"$set": changes})
        return counts

    def replace_summaries_with_bodies(
        self, source: str, bodies: dict[str, str], *, dry_run: bool = False
    ) -> dict[str, int]:
        """요약 자리에 **본문**을 넣는다 — 이미 값이 있어도 덮는다. 다른 필드는 쓰지 않는다.

        `fill_missing_summaries()`와 일부러 다르다. 저것은 **비어 있는** 자리만 채운다. 여기서
        고치는 문서들은 비어 있지 않았다 — 기관명·시상 내역이 요약 자리에 들어 있었고(2026-12-12
        기준 9,046건), 비어 있지 않다는 이유로 저 메서드는 그것을 그대로 남긴다.

        덮어쓰는 것이 안전한 까닭: 넣는 값은 그 공고의 상세 응답에서 온 본문이고, 지우는 값은
        같은 원본의 **다른 필드**(기관명)라서 원본에 그대로 남아 있다 — 잃는 것이 없다.

        `bodies`에 없는 원본 ID는 건드리지 않는다. 본문을 못 받은 공고의 요약을 비우면,
        고치는 일이 지우는 일이 된다.
        """
        counts = {"matched": 0, "replaced": 0, "already": 0, "common_missing": 0}
        for native_id, body in bodies.items():
            if not body:
                continue
            doc = self._collection.find_one(
                {"source": source, "source_native_id": native_id}, {"summary": 1}
            )
            if doc is None:
                counts["common_missing"] += 1
                continue
            counts["matched"] += 1
            if doc.get("summary") == body:
                counts["already"] += 1
                continue
            counts["replaced"] += 1
            if not dry_run:
                self._collection.update_one({"_id": doc["_id"]}, {"$set": {"summary": body}})
        return counts

    # ── 조회 ────────────────────────────────────────────────────────────

    def card_page(
        self,
        *,
        day: date,
        main: str | None,
        subs: list[str],
        include_expired: bool,
        today_only: bool,
        keyword: str | None = None,
        skip: int,
        limit: int,
    ) -> dict:
        """공개 필터를 먼저 적용하고 같은 시각의 공고는 고유 ID로 정렬한다."""
        query = build_filter_query(main_category=main, sub_categories=subs)
        if not include_expired:
            query["period_status"] = {"$ne": "expired"}
            query["$nor"] = [{"period_end": {"$gt": "", "$lt": day.isoformat()}}]
        if today_only:
            start = datetime.combine(day, time.min, ZoneInfo("Asia/Seoul"))
            query["first_collected_at"] = {"$gte": start, "$lt": start + timedelta(days=1)}
        if keyword:
            query = build_regex_query(query, keyword)
        order = "first_collected_at" if today_only else "last_seen_at"
        fields = (
            "title source source_native_id category detail_url summary period_status period_start "
            "period_end raw_period_text main_category sub_categories regions application_url "
            "eligibility_rule eligibility_confidence collected_content.activity_mode "
            "collected_content.activity_regions first_collected_at last_seen_at"
        ).split()
        rows = (
            self._collection.find(query, dict.fromkeys(fields, 1))
            .sort([(order, -1), ("_id", -1)])
            .skip(skip)
            .limit(limit)
        )
        items = list(rows)
        for row in items:
            if row.get("summary"):
                row["summary"] = row["summary"][:141]
        return {"items": items, "total": self._collection.count_documents(query)}

    def category_counts(self) -> dict[str, int]:
        """대분류와 중분류 조합별 공개 건수를 집계한 후 코드별로 합산한다."""
        rows = self._collection.aggregate(
            [
                {"$match": build_filter_query()},
                {
                    "$group": {
                        "_id": {"main": "$main_category", "subs": "$sub_categories"},
                        "count": {"$sum": 1},
                    }
                },
            ]
        )
        counts: Counter[str] = Counter()
        for row in rows:
            key = row["_id"]
            if key.get("main"):
                counts[key["main"]] += row["count"]
                for sub in set(key.get("subs") or []):
                    counts[sub] += row["count"]
        return dict(counts)

    def backfill_categories(
        self, *, apply: bool, limit: int, fallback: CategoryFallback | None = None
    ) -> dict:
        """원본을 묶어 읽어 탐색 분류만 보충한다. 재수집과 경합한 문서는 건너뛴다."""
        stats: Counter[str] = Counter()
        sources: dict[str, Counter[str]] = defaultdict(Counter)
        fields = (
            "summary",
            "_category_ai",
            "source",
            "source_native_id",
            "category",
            "title",
            "main_category",
            "sub_categories",
            "last_seen_at",
        )
        docs = self._collection.find({}, dict.fromkeys(fields, 1)).sort("_id", 1).limit(limit)
        while batch := list(islice(docs, 500)):
            by_source: dict[str, list[dict]] = defaultdict(list)
            for doc in batch:
                by_source[doc["source"]].append(doc)
            for source, items in by_source.items():
                raw = self._raw_for_categories(source, items)
                for item in items:
                    result = classify(item, raw.get(item["source_native_id"]))
                    sources[source]["total"] += 1
                    sources[source][_fill_sub_categories(item, result, fallback)] += 1
                    stats["total"] += 1
                    stats[result["main_category"] or "unknown"] += 1
                    stats.update(result["sub_categories"])
                    if not result["sub_categories"]:
                        stats["without_sub"] += 1
                    # `result`에 없는 `_category_ai`는 지워야 할 값이라 따로 견준다.
                    if all(item.get(k) == result.get(k) for k in {*result, "_category_ai"}):
                        continue
                    stats["changed"] += 1
                    if apply:
                        stats["updated" if self._save_categories(item, result) else "conflict"] += 1
        if fallback:
            stats["ai_calls"] = fallback.calls
            stats["ai_errors"] = fallback.errors
            for reason, count in fallback.rejections.items():
                stats[f"ai_rejected_{reason}"] = count
            if fallback.error_status:
                stats["ai_error_status"] = fallback.error_status
        return {**stats, "sources": dict(sources)}

    def _raw_for_categories(self, source: str, items: list[dict]) -> dict[str, dict]:
        """분류에 쓰는 원본 필드를 한 번에 읽는다."""
        if source not in SOURCE_NORMALIZERS:
            return {}
        ids = [item["source_native_id"] for item in items]
        found = self._db[f"raw_{source}"].find(
            {"source_native_id": {"$in": ids}},
            dict.fromkeys(("source_native_id", *RAW_FIELDS), 1),
        )
        return {row["source_native_id"]: row for row in found}

    def _save_categories(self, item: dict, result: dict) -> bool:
        def update(session=None):
            doc = self._collection.find_one_and_update(
                {
                    k: item.get(k)
                    for k in (
                        "_id",
                        "last_seen_at",
                        "_category_ai",
                        "summary",
                        "category",
                        "title",
                        "main_category",
                        "sub_categories",
                    )
                },
                {
                    "$set": result,
                    **({} if "_category_ai" in result else {"$unset": {"_category_ai": ""}}),
                },
                return_document=True,
                session=session,
            )
            if doc and get_settings().ai_index_events_enabled:
                self._emit_search_event(doc, session=session)
            if doc:
                invalidate(self._db, session=session)
            return doc is not None

        if get_settings().ai_index_events_enabled:
            with self._db.client.start_session() as session:
                return session.with_transaction(update)
        return update()

    def find_many(
        self,
        *,
        source: str | None = None,
        category: str | None = None,
        main_category: str | None = None,
        sub_categories: list[str] | None = None,
        period_status: str | None = None,
        region: str | None = None,
        keyword: str | None = None,
        keyword_match: str = "text",
        publish_status: str | None = None,
        include_merged: bool = False,
        include_unpublished: bool = False,
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[list[dict], int]:
        return self._search.find_many(
            source=source,
            category=category,
            main_category=main_category,
            sub_categories=sub_categories,
            period_status=period_status,
            region=region,
            keyword=keyword,
            keyword_match=keyword_match,
            publish_status=publish_status,
            include_merged=include_merged,
            include_unpublished=include_unpublished,
            skip=skip,
            limit=limit,
        )

    def find_many_cursor(
        self,
        *,
        source: str | None = None,
        category: str | None = None,
        main_category: str | None = None,
        sub_categories: list[str] | None = None,
        period_status: str | None = None,
        region: str | None = None,
        keyword: str | None = None,
        eligibility_field: str | None = None,
        deadline_before: str | None = None,
        deadline_after: str | None = None,
        publish_status: str | None = None,
        include_merged: bool = False,
        include_unpublished: bool = False,
        cursor: str | None = None,
        limit: int = 20,
    ) -> tuple[list[dict], str | None]:
        return self._search.find_many_cursor(
            source=source,
            category=category,
            main_category=main_category,
            sub_categories=sub_categories,
            period_status=period_status,
            region=region,
            keyword=keyword,
            eligibility_field=eligibility_field,
            deadline_before=deadline_before,
            deadline_after=deadline_after,
            publish_status=publish_status,
            include_merged=include_merged,
            include_unpublished=include_unpublished,
            cursor=cursor,
            limit=limit,
        )

    def open_postings(self, today: date) -> list[dict]:
        return self._search.open_postings(today)

    def find_by_ids(self, ids: list[str]) -> list[dict]:
        keys = dict.fromkeys(ObjectId(i) for i in ids if ObjectId.is_valid(i))
        if not keys:
            return []
        rows = {d["_id"]: d for d in self._collection.find({"_id": {"$in": list(keys)}})}
        return [rows[key] for key in keys if key in rows]

    def find_by_id(self, activity_id: str) -> dict | None:
        if not ObjectId.is_valid(activity_id):
            return None
        return self._collection.find_one({"_id": ObjectId(activity_id)})

    def find_by_opportunity_id(self, opportunity_id: str) -> dict | None:
        """`opportunity_id`(`f"{source}:{source_native_id}"`)로 대표 공고 문서 하나를 조회한다.

        원문(raw)에서 대표 공고로 잇는 지점 — `RawRepository.find_by_native_id(native_id)`로 얻은
        raw 문서의 `source`+`source_native_id`로 이 값을 그대로 계산할 수 있으므로, Mongo
        `_id`(재생성 시 값이 바뀔 수 있음)가 아니라 이 안정 식별자로 raw→common을 연결한다(정제
        배치의 `apply_*` 메서드들이 같은 키로 갱신하는 것과 동일한 원칙). 없으면 None."""
        return self._collection.find_one({"opportunity_id": opportunity_id})

    def delete_by_id(self, activity_id: str) -> bool:
        if not ObjectId.is_valid(activity_id):
            return False

        def delete(session=None):
            result = self._collection.delete_one({"_id": ObjectId(activity_id)}, session=session)
            if result.deleted_count and get_settings().ai_index_events_enabled:
                SearchEventRepository(self._db).emit(activity_id, "deleted", session=session)
            if result.deleted_count:
                invalidate(self._db, session=session)
            return result.deleted_count == 1

        if get_settings().ai_index_events_enabled:
            with self._db.client.start_session() as session:
                return session.with_transaction(delete)
        return delete()

    # ── 타입 조회(read-side typed access) ────────────────────────────────
    # RawRepository.find_many_typed()와 동일한 패턴 — 변환 규칙 자체는 activity_dto_mapper.py.

    def find_many_typed(
        self,
        *,
        source: str | None = None,
        category: str | None = None,
        main_category: str | None = None,
        sub_categories: list[str] | None = None,
        period_status: str | None = None,
        region: str | None = None,
        keyword: str | None = None,
        publish_status: str | None = None,
        include_merged: bool = False,
        include_unpublished: bool = False,
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[list[CommonActivity], int]:
        docs, total = self.find_many(
            source=source,
            category=category,
            main_category=main_category,
            sub_categories=sub_categories,
            period_status=period_status,
            region=region,
            keyword=keyword,
            publish_status=publish_status,
            include_merged=include_merged,
            include_unpublished=include_unpublished,
            skip=skip,
            limit=limit,
        )
        return [to_dto(doc) for doc in docs], total

    def find_by_id_typed(self, activity_id: str) -> CommonActivity | None:
        doc = self.find_by_id(activity_id)
        if doc is None:
            return None
        return to_dto(doc)

    def find_by_opportunity_id_typed(self, opportunity_id: str) -> CommonActivity | None:
        doc = self.find_by_opportunity_id(opportunity_id)
        if doc is None:
            return None
        return to_dto(doc)

    def _refine(self, method: str, opportunity_id: str, **kwargs) -> bool:
        if not get_settings().ai_index_events_enabled:
            return bool(getattr(self._refinement, method)(opportunity_id, **kwargs))

        def update(session):
            writer = ActivityRefinementWriter(self._collection, session=session)
            result = getattr(writer, method)(opportunity_id, **kwargs)
            if result:
                doc = self._collection.find_one({"opportunity_id": opportunity_id}, session=session)
                assert doc is not None
                self._emit_search_event(doc, session=session)
            return bool(result)

        with self._db.client.start_session() as session:
            return session.with_transaction(update)

    # ── 정제 결과 쓰기(위임) ─────────────────────────────────────────────

    def apply_refinement(
        self,
        opportunity_id: str,
        *,
        organization: OrganizationInfo | None,
        application: ApplicationInfo | None,
        benefits: list[BenefitItem],
        regions: list[str],
        tags: list[str],
        status: str | None,
        confidence: float,
    ) -> bool:
        return self._refine(
            "apply_refinement",
            opportunity_id,
            organization=organization,
            application=application,
            benefits=benefits,
            regions=regions,
            tags=tags,
            status=status,
            confidence=confidence,
        )

    def apply_category(self, opportunity_id: str, *, category: str, confidence: float) -> bool:
        return self._refine(
            "apply_category", opportunity_id, category=category, confidence=confidence
        )

    def apply_eligibility_rule(
        self, opportunity_id: str, *, rule: EligibilityRule | None, confidence: float
    ) -> bool:
        return self._refine(
            "apply_eligibility_rule", opportunity_id, rule=rule, confidence=confidence
        )

    def apply_refinement_version(
        self,
        opportunity_id: str,
        *,
        content_hash: str | None,
        version: int,
        pipeline_version: int | None,
    ) -> bool:
        return self._refine(
            "apply_refinement_version",
            opportunity_id,
            content_hash=content_hash,
            version=version,
            pipeline_version=pipeline_version,
        )

    def apply_publish_status(
        self, opportunity_id: str, *, publish_status: str, quality_issues: list[str]
    ) -> bool:
        changed = self._refine(
            "apply_publish_status",
            opportunity_id,
            publish_status=publish_status,
            quality_issues=quality_issues,
        )

        if changed:
            invalidate(self._db)
        return changed

    def set_publish_status(self, activity_id: str, *, publish_status: str) -> bool:
        """관리자 품질 검토 화면이 Mongo `_id`(`activity_id`)로 지정한 문서의 `publish_status`를
        직접 덮어쓴다. 정제 배치 전용인 `apply_publish_status()`(opportunity_id 기준)와 별개
        경로다 — 관리자는 활동을 `GET /activities/{activity_id}`와 동일한 `_id`로 다루므로 여기서도
        그 키를 그대로 쓴다.

        `quality_issues`는 건드리지 않는다 — 그 값은 품질 게이트가 왜 검토 대상으로 판정했는지
        보여주는 감사 기록이라, 관리자가 상태만 바꾼다고 사유 자체가 사라지면 안 된다(예: 검토
        대상을 공개로 승인해도 "원래 신뢰도가 낮았다"는 이력은 남아야 나중에 검토 품질을 되짚어볼
        수 있다). 대상 문서가 없으면(또는 `activity_id`가 유효한 ObjectId가 아니면) False를
        반환하고 아무것도 하지 않는다."""
        if not ObjectId.is_valid(activity_id):
            return False

        def update(session=None):
            doc = self._collection.find_one_and_update(
                {"_id": ObjectId(activity_id)},
                {"$set": {"publish_status": publish_status}},
                return_document=True,
                session=session,
            )
            if doc and get_settings().ai_index_events_enabled:
                assert doc is not None
                self._emit_search_event(doc, session=session)
            if doc:
                invalidate(self._db, session=session)
            return doc is not None

        if get_settings().ai_index_events_enabled:
            with self._db.client.start_session() as session:
                return session.with_transaction(update)
        return update()

    def _merge_change(self, method: str, *args, **kwargs) -> bool:
        if not get_settings().ai_index_events_enabled:
            changed = bool(getattr(self._merge, method)(*args, **kwargs))
            if changed:
                invalidate(self._db)
            return changed

        def update(session):
            merger = ActivityMergeRepository(self._collection, session=session)
            result = getattr(merger, method)(*args, **kwargs)
            if merger.changed:
                invalidate(self._db, session=session)
            for opportunity_id in merger.changed:
                doc = self._collection.find_one({"opportunity_id": opportunity_id}, session=session)
                if doc:
                    self._emit_search_event(doc, session=session)
            return bool(result)

        with self._db.client.start_session() as session:
            return session.with_transaction(update)

    # ── 병합/원복(위임) ──────────────────────────────────────────────────

    def repost_subjects(self, source: str = "") -> list[RepostSubject]:
        """재게시 판정에 필요한 칸만 읽는다. `source`가 비면 전체 소스다.

        본문을 읽지 않으므로 전체를 한 번에 올려도 메모리를 거의 쓰지 않는다. 판정이 그룹 전체를
        봐야 해서 쪼개 읽을 수 없다.
        """
        query: dict = {"opportunity_id": {"$nin": [None, ""]}}
        if source:
            query["source"] = source
        fields = (
            "opportunity_id",
            "source",
            "title",
            "category",
            "period_end",
            "first_collected_at",
            "organization.name",
            "regions",
            "merged_into",
        )
        return [
            RepostSubject(
                opportunity_id=doc["opportunity_id"],
                source=doc["source"],
                title=doc.get("title"),
                category=doc.get("category"),
                period_end=doc.get("period_end"),
                first_collected_at=doc["first_collected_at"],
                organization=(doc.get("organization") or {}).get("name") or "",
                regions=tuple(str(one) for one in doc.get("regions") or ()),
                merged_into=doc.get("merged_into") or None,
            )
            for doc in self._collection.find(query, dict.fromkeys(fields, 1))
        ]

    def merge_documents(
        self, primary_opportunity_id: str, duplicate_opportunity_id: str, *, confidence: float
    ) -> bool:
        return self._merge_change(
            "merge_documents",
            primary_opportunity_id,
            duplicate_opportunity_id,
            confidence=confidence,
        )

    def unmerge_document(self, duplicate_opportunity_id: str) -> bool:
        return self._merge_change("unmerge_document", duplicate_opportunity_id)
