"""
ActivityRepository — `common_activities` 컬렉션에 대한 유일한 데이터 접근 지점.

역할/범위: MongoDB 쿼리(find/insert/update)는 이 파일 안에서만 작성한다. 서비스 계층과 라우터는
pymongo 문법을 몰라도 되고, 이 클래스의 메서드 시그니처(파이썬 값 in/out)만 알면 된다 — DB를 바꾸거나
쿼리를 최적화해도 이 파일만 고치면 되는 것이 레이어 분리의 목적(docs/layer-responsibilities.md 참고).

`src/api/repositories/`가 아니라 `src/common/repositories/`에 두는 이유: FastAPI 서비스뿐 아니라
`scripts/run_collectors.py`도 이 클래스로 upsert한다(RawRepository와 동일한 이유 —
docs/mongodb-schema.md "RawRepository" 절 참고). `scripts/run_collectors.py`가 `src.api`를 import하면
계층 경계가 흐려지므로, API 외부에서도 쓰이는 리포지토리는 `src/common/repositories/`에 둔다.

중복 방지: upsert_one()이 (source, source_native_id) 복합키로 update_one(..., upsert=True)를 수행한다.
DB 레벨 유니크 인덱스(src/api/core/db.py의 ensure_indexes)와 이 upsert 로직이 이중으로 중복을 막는다.
"""

import dataclasses
from dataclasses import fields as dataclass_fields
from datetime import datetime, timezone

from bson import ObjectId
from pymongo.database import Database

from src.common.dto.common_activity import (
    ApplicationInfo,
    BenefitItem,
    CommonActivity,
    CrossSourceRef,
    EligibilityCondition,
    EligibilityRule,
    EligibilityRuleGroup,
    OrganizationInfo,
)


class ActivityRepository:
    def __init__(self, db: Database):
        self._collection = db["common_activities"]

    def upsert_one(self, activity: dict) -> str:
        """(source, source_native_id) 기준으로 upsert. 반환값은 문서의 _id(문자열).

        신규 문서면 first_collected_at을 지금 시각으로 채우고, 기존 문서면 그대로 두고 last_seen_at만
        갱신한다 — "언제 처음 발견했는지"는 재수집돼도 덮어쓰지 않는다(감사 추적 목적).
        """
        now = datetime.now(timezone.utc)
        # opportunity_id는 항상 서버가 source+source_native_id로 재계산한다 — normalize_item()이
        # 이미 같은 값을 채워 보내지만, PUT /activities로 클라이언트가 직접 이 값을 보내거나 다른
        # 값을 실어 보내는 경우까지 대비해 여기서 한 번 더 확정한다(src/api/schemas/activity.py의
        # ActivityRead.opportunity_id 설명 참고).
        opportunity_id = f"{activity['source']}:{activity['source_native_id']}"
        result = self._collection.find_one_and_update(
            {"source": activity["source"], "source_native_id": activity["source_native_id"]},
            {
                "$set": {**activity, "opportunity_id": opportunity_id, "last_seen_at": now},
                "$setOnInsert": {"first_collected_at": now},
            },
            upsert=True,
            return_document=True,
        )
        assert result is not None  # upsert=True + return_document=True는 항상 문서를 반환한다
        return str(result["_id"])

    def upsert_many(self, activities: list[dict]) -> int:
        """여러 건을 순차 upsert하고 처리 건수를 반환한다.

        데모/초기 규모(사이트당 수십~수백 건)에서는 순차 upsert로 충분히 빠르다. 건수가 커지면
        bulk_write(UpdateOne(..., upsert=True) 목록)로 교체 — 이 메서드의 시그니처는 그대로 유지 가능.
        """
        count = 0
        for activity in activities:
            self.upsert_one(activity)
            count += 1
        return count

    def find_many(
        self,
        *,
        source: str | None = None,
        category: str | None = None,
        period_status: str | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[list[dict], int]:
        query: dict = {}
        if source:
            query["source"] = source
        if category:
            query["category"] = category
        if period_status:
            query["period_status"] = period_status

        total = self._collection.count_documents(query)
        cursor = self._collection.find(query).sort("last_seen_at", -1).skip(skip).limit(limit)
        return list(cursor), total

    def find_by_id(self, activity_id: str) -> dict | None:
        if not ObjectId.is_valid(activity_id):
            return None
        return self._collection.find_one({"_id": ObjectId(activity_id)})

    def delete_by_id(self, activity_id: str) -> bool:
        if not ObjectId.is_valid(activity_id):
            return False
        result = self._collection.delete_one({"_id": ObjectId(activity_id)})
        return result.deleted_count == 1

    # ── 타입 조회(read-side typed access) ────────────────────────────────
    # RawRepository.find_many_typed()와 동일한 패턴 — CommonActivity가 기대하는 필드만 문서에서
    # 뽑아 채운다(문서에 없는 필드는 None, 여분 필드는 무시).

    # find_many_typed()/find_by_id_typed()가 dict를 dataclass로 복원할 때 일반 규칙(doc.get())으로
    # 안 되는 필드들 — 리스트 계열은 문서에 키가 아예 없을 때 None이 아니라 빈 리스트로 채워야
    # dataclass의 default_factory=list와 실제 동작이 일치한다(kwargs에 None을 명시적으로 넘기면
    # default_factory가 적용되지 않으므로). organization/application/benefits는 중첩 dataclass로도
    # 감싸야 한다.
    _SPECIAL_FIELDS = {
        "organization", "application", "benefits", "also_available_on", "regions", "tags", "eligibility_rule",
    }

    @staticmethod
    def _eligibility_rule_from_doc(rule_doc: dict | None) -> EligibilityRule | None:
        if not rule_doc:
            return None
        groups = [
            EligibilityRuleGroup(conditions=[EligibilityCondition(**c) for c in group.get("conditions", [])])
            for group in rule_doc.get("groups", [])
        ]
        return EligibilityRule(groups=groups, manual_checks=list(rule_doc.get("manual_checks", [])))

    def _to_dto(self, doc: dict) -> CommonActivity:
        kwargs = {f.name: doc.get(f.name) for f in dataclass_fields(CommonActivity) if f.name not in self._SPECIAL_FIELDS}
        kwargs["also_available_on"] = [CrossSourceRef(**ref) for ref in (doc.get("also_available_on") or [])]
        organization = doc.get("organization")
        kwargs["organization"] = OrganizationInfo(**organization) if organization else None
        application = doc.get("application")
        kwargs["application"] = ApplicationInfo(**application) if application else None
        kwargs["benefits"] = [BenefitItem(**b) for b in (doc.get("benefits") or [])]
        kwargs["regions"] = list(doc.get("regions") or [])
        kwargs["tags"] = list(doc.get("tags") or [])
        kwargs["eligibility_rule"] = self._eligibility_rule_from_doc(doc.get("eligibility_rule"))
        # Mongo 문서에서 동적으로 뽑은 값이라 정적으로 필드 타입을 검증할 수 없다 — 실제 정합성은
        # tests/unit/test_common_activity_dto.py가 필드명 집합 비교로 대신 보장한다.
        return CommonActivity(**kwargs)  # type: ignore[arg-type]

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
        """REQ-F-008 정제 결과를 기존 문서에 얹는다(수집 파이프라인이 만드는 필드는 건드리지
        않는다 — upsert_one()과 별개 경로). `opportunity_id`로 대상을 찾는다: 소스+원본ID로
        재계산 가능한 안정 키라 정제 배치가 (source, source_native_id) 조합을 따로 안 들고
        있어도 된다. 대상 문서가 없으면(아직 수집 전 등) False를 반환하고 아무것도 하지 않는다."""
        result = self._collection.update_one(
            {"opportunity_id": opportunity_id},
            {
                "$set": {
                    "organization": dataclasses.asdict(organization) if organization else None,
                    "application": dataclasses.asdict(application) if application else None,
                    "benefits": [dataclasses.asdict(b) for b in benefits],
                    "regions": regions,
                    "tags": tags,
                    "status": status,
                    "refinement_confidence": confidence,
                    "refined_at": datetime.now(timezone.utc),
                }
            },
        )
        return result.matched_count == 1

    def apply_category(self, opportunity_id: str, *, category: str, confidence: float) -> bool:
        """REQ-F-010 카테고리 재분류 결과를 기존 문서에 얹는다 — `apply_refinement()`과 별개
        경로(카테고리 분류는 REQ-F-008과 다른 함수/스키마를 쓰므로 결과 모양이 다르다). `category`
        자체를 덮어쓰고, 언제·얼마나 확신을 갖고 분류했는지는 `category_confidence`/
        `category_classified_at`에 감사 기록으로 남긴다."""
        result = self._collection.update_one(
            {"opportunity_id": opportunity_id},
            {
                "$set": {
                    "category": category,
                    "category_confidence": confidence,
                    "category_classified_at": datetime.now(timezone.utc),
                }
            },
        )
        return result.matched_count == 1

    def apply_eligibility_rule(
        self, opportunity_id: str, *, rule: EligibilityRule | None, confidence: float
    ) -> bool:
        """REQ-F-011 자격조건 구조화 결과를 기존 문서에 얹는다 — `apply_refinement()`/
        `apply_category()`와 같은 패턴(별개 경로, opportunity_id로 대상 조회). `rule`이
        `None`이면(구조화할 자연어 서술 자체가 없었던 경우) `eligibility_rule` 필드를 명시적으로
        `null`로 덮어쓴다 — 재정제 시 이전 결과가 stale하게 남지 않도록."""
        result = self._collection.update_one(
            {"opportunity_id": opportunity_id},
            {
                "$set": {
                    "eligibility_rule": dataclasses.asdict(rule) if rule else None,
                    "eligibility_confidence": confidence,
                    "eligibility_classified_at": datetime.now(timezone.utc),
                }
            },
        )
        return result.matched_count == 1

    def find_many_typed(
        self,
        *,
        source: str | None = None,
        category: str | None = None,
        period_status: str | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[list[CommonActivity], int]:
        docs, total = self.find_many(
            source=source, category=category, period_status=period_status, skip=skip, limit=limit
        )
        return [self._to_dto(doc) for doc in docs], total

    def find_by_id_typed(self, activity_id: str) -> CommonActivity | None:
        doc = self.find_by_id(activity_id)
        if doc is None:
            return None
        return self._to_dto(doc)
