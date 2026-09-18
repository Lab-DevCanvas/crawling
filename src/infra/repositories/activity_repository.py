"""
ActivityRepository — `common_activities` 컬렉션에 대한 유일한 데이터 접근 지점.

역할/범위: MongoDB 쿼리(find/insert/update)는 이 파일 안에서만 작성한다. 서비스 계층과 라우터는
pymongo 문법을 몰라도 되고, 이 클래스의 메서드 시그니처(파이썬 값 in/out)만 알면 된다 — DB를 바꾸거나
쿼리를 최적화해도 이 파일만 고치면 되는 것이 레이어 분리의 목적(docs/layer-responsibilities.md 참고).

`src/api/repositories/`가 아니라 `src/infra/repositories/`에 두는 이유: FastAPI 서비스뿐 아니라
`scripts/run_collectors.py`도 이 클래스로 upsert한다(RawRepository와 동일한 이유 —
docs/mongodb-schema.md "RawRepository" 절 참고). `scripts/run_collectors.py`가 `src.api`를 import하면
계층 경계가 흐려지므로, API 외부에서도 쓰이는 리포지토리는 `src/infra/repositories/`에 둔다.

중복 방지: upsert_one()이 (source, source_native_id) 복합키로 update_one(..., upsert=True)를 수행한다.
DB 레벨 유니크 인덱스(src/api/core/db.py의 ensure_indexes)와 이 upsert 로직이 이중으로 중복을 막는다.
"""

import dataclasses
import logging
import re
from dataclasses import fields as dataclass_fields
from datetime import datetime, timezone

from bson import ObjectId
from pymongo.database import Database

from src.core.types.persistence.common_activity import (
    ApplicationInfo,
    BenefitItem,
    CommonActivity,
    CrossSourceRef,
    EligibilityCondition,
    EligibilityRule,
    EligibilityRuleGroup,
    OrganizationInfo,
)
from src.core.services.quality_gate import PUBLISHED

logger = logging.getLogger("taco_infocroll.api")

# REQ-F-015 — 키워드 검색이 대상으로 삼는 텍스트 필드(db.py의 idx_text_search와 동일한 필드
# 집합을 가리켜야 한다 — 둘이 어긋나면 "$text 인덱스는 A/B/C를 색인하는데 정규식 폴백은
# B/C만 본다" 같은 조용한 불일치가 생긴다).
_KEYWORD_REGEX_FIELDS = ("title", "organization.name", "summary")

# REQ-DA-001 — CommonActivity.schema_version/processing_version(src/core/types/persistence/common_activity.py
# 클래스 docstring 참고)의 현재값. upsert_one()이 매 upsert마다 이 상수로 덮어써 "필수 저장"을
# 쓰기 경로 자체가 보장한다. 스키마/파이프라인이 하위호환되지 않게 바뀌면 여기 값을 올린다.
CURRENT_SCHEMA_VERSION = 1
CURRENT_PROCESSING_VERSION = 1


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
                "$set": {
                    **activity,
                    "opportunity_id": opportunity_id,
                    "last_seen_at": now,
                    # REQ-DA-001 처리 규칙 3 "schema_version/processing_version을 필수 저장한다" —
                    # 신규/재수집 upsert 모두 항상 현재 버전으로 덮어쓴다(opportunity_id와 동일한
                    # "서버가 매번 재확정" 패턴, src/core/types/persistence/common_activity.py 참고).
                    "schema_version": CURRENT_SCHEMA_VERSION,
                    "processing_version": CURRENT_PROCESSING_VERSION,
                },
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

    def _build_filter_query(
        self,
        *,
        source: str | None,
        category: str | None,
        period_status: str | None,
        region: str | None,
        publish_status: str | None,
        include_merged: bool,
        include_unpublished: bool,
    ) -> dict:
        """REQ-F-015 — `find_many()`와 키워드 검색(`_find_many_with_keyword*`)이 공유하는 필터
        조건 빌더. 필터 필드(source/category/period_status/region/publish_status)를 한 곳에서만
        조립해, 검색 경로를 추가하면서 같은 필터 로직을 중복 작성하지 않기 위함."""
        query: dict = {}
        if source:
            query["source"] = source
        if category:
            query["category"] = category
        if period_status:
            query["period_status"] = period_status
        if region:
            # REQ-F-015 처리 규칙 1 "지역은 필터 필드로 저장한다" — regions는 배열 필드라 스칼라
            # 값과 비교하면 Mongo가 자동으로 "배열이 이 값을 포함하는지"로 해석한다.
            query["regions"] = region
        if not include_merged:
            # REQ-F-012 — 다른 문서에 흡수된 복제본은 기본적으로 목록에서 숨긴다(병합의 목적 자체가
            # "여러 소스의 같은 활동을 하나로 보여주는 것"이므로). 관리자가 병합 현황을 보거나
            # 원복 대상을 찾을 때만 include_merged=True로 전체를 본다.
            query["merged_into"] = None
        if publish_status:
            # REQ-F-027 — 관리자 품질 검토 화면(review-queue)이 publish_status로 직접 필터링할 때
            # 쓴다. 명시적으로 값을 지정한 경우이므로 아래 include_unpublished 기반 기본 노출 규칙
            # (레거시 문서 $exists:False 포함)은 적용하지 않는다 — "REVIEW_REQUIRED만 보고 싶다"는
            # 요청에 레거시 문서까지 섞이면 안 되기 때문.
            query["publish_status"] = publish_status
        elif not include_unpublished:
            # REQ-F-014/REQ-F-015 — 일반 조회·검색은 PUBLISHED만 노출한다(REQ-F-015 입력 정의
            # "publish_status=PUBLISHED인 Opportunity"). `publish_status` 필드 자체가 없는
            # 레거시 문서(이 필드가 추가되기 전에 저장됐거나, 아직 REQ-F-008 정제 배치를 한 번도
            # 안 거친 문서)까지 숨기면 안 된다 — CommonActivity.publish_status의 기본값이
            # "PUBLISHED"인 것과 같은 이유("정보가 없다"를 "품질이 나쁘다"로 취급하지 않는다,
            # src/core/services/quality_gate.py 참고). $exists: False로 그 경우를 명시적으로
            # 함께 포함시킨다.
            query["$or"] = [{"publish_status": PUBLISHED}, {"publish_status": {"$exists": False}}]
        return query

    def find_many(
        self,
        *,
        source: str | None = None,
        category: str | None = None,
        period_status: str | None = None,
        region: str | None = None,
        keyword: str | None = None,
        publish_status: str | None = None,
        include_merged: bool = False,
        include_unpublished: bool = False,
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[list[dict], int]:
        """REQ-F-015 — `keyword`가 주어지면 제목/기관명/요약에 대한 키워드 검색을 추가로 적용한다
        (아래 `_find_many_with_keyword()` 참고). 나머지 필터(source/category/period_status/
        region/publish_status)는 키워드 유무와 무관하게 동일하게 적용된다 — "필터만" 조회와
        "키워드+필터" 조회가 서로 다른 쿼리 빌더를 갖지 않도록 하나의 메서드로 유지한다."""
        query = self._build_filter_query(
            source=source,
            category=category,
            period_status=period_status,
            region=region,
            publish_status=publish_status,
            include_merged=include_merged,
            include_unpublished=include_unpublished,
        )

        if keyword:
            return self._find_many_with_keyword(query, keyword, skip=skip, limit=limit)

        total = self._collection.count_documents(query)
        cursor = self._collection.find(query).sort("last_seen_at", -1).skip(skip).limit(limit)
        return list(cursor), total

    def _find_many_with_keyword(self, base_query: dict, keyword: str, *, skip: int, limit: int) -> tuple[list[dict], int]:
        """REQ-F-015 처리 규칙 1 "제목·기관·본문 요약은 텍스트 색인" — MongoDB 네이티브 `$text`
        인덱스(`src/api/core/db.py`의 `idx_text_search`)로 검색한다. `$text`는 텍스트 인덱스가
        없거나(실제 Mongo에서 아직 `ensure_indexes()`가 안 돌았을 때) 드라이버가 지원하지 않으면
        (`mongomock` — 이 저장소 테스트 전체가 실제 Mongo 없이 mongomock으로 돈다는 원칙,
        `docs/testing.md` 참고) 예외를 던진다. 그 경우 `$regex` 기반 부분 일치로 폴백한다 —
        `_ensure_common_activity_validator()`가 mongomock의 `collMod` 미지원을 잡아넘기는 것과
        같은 방어적 패턴(REQ-F-015에서는 이 폴백이 "실패해도 매번 재처리 큐에 넣지 않고 그 자리에서
        대체 경로로 서비스를 계속한다"는 판단까지 겸한다 — 아래 docs/mongodb-schema.md REQ-F-015
        절 "예외 처리" 설명 참고)."""
        text_query = {**base_query, "$text": {"$search": keyword}}
        try:
            total = self._collection.count_documents(text_query)
            cursor = (
                self._collection.find(text_query, {"_search_score": {"$meta": "textScore"}})
                .sort([("_search_score", {"$meta": "textScore"})])
                .skip(skip)
                .limit(limit)
            )
            return list(cursor), total
        except Exception as e:  # noqa: BLE001 — mongomock $text 미지원 + 실제 Mongo에서 텍스트 인덱스가
            # 아직 없는 경우까지 함께 방어한다(REQ-DA-001 validator 예외 처리와 동일한 원칙).
            logger.warning("$text 검색 실패, 정규식 폴백으로 대체함(keyword=%r): %s", keyword, e)
            return self._find_many_with_keyword_regex(base_query, keyword, skip=skip, limit=limit)

    def _find_many_with_keyword_regex(
        self, base_query: dict, keyword: str, *, skip: int, limit: int
    ) -> tuple[list[dict], int]:
        """`_find_many_with_keyword()`의 폴백 경로 — `$text`가 안 되는 환경(mongomock 테스트)에서도
        같은 필드 집합(`_KEYWORD_REGEX_FIELDS`)에 대해 대소문자 무시 부분 일치를 수행한다.
        `base_query`가 이미 자체 `$or`(publish_status 기본 노출 규칙)를 가질 수 있으므로, 단순히
        새 `$or`를 덧붙이면 딕셔너리 키가 덮어써진다 — `$and`로 두 조건을 함께 묶어 그 충돌을
        피한다."""
        pattern = re.compile(re.escape(keyword), re.IGNORECASE)
        keyword_clause = {"$or": [{field: pattern} for field in _KEYWORD_REGEX_FIELDS]}
        regex_query = {"$and": [base_query, keyword_clause]} if base_query else keyword_clause
        total = self._collection.count_documents(regex_query)
        cursor = self._collection.find(regex_query).sort("last_seen_at", -1).skip(skip).limit(limit)
        return list(cursor), total

    def find_many_cursor(
        self,
        *,
        source: str | None = None,
        category: str | None = None,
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
        """REQ-IF-001 — 공개 검색 API(`GET /activities/search`)를 위한 커서 기반 조회.

        `find_many()`(오프셋 페이지네이션, REQ-F-014/015)와 별개 메서드로 둔 이유: 오프셋
        페이지네이션(skip/limit)은 순회 도중 문서가 삽입/삭제되면 이미 지나간 페이지의 항목이
        다음 페이지에 다시 나타나거나(중복) 아직 안 지나간 항목이 건너뛰어지는(누락) 문제가
        구조적으로 있다 — skip이 "몇 번째부터"라는 상대 위치라서 그 앞의 문서 수가 바뀌면 같이
        밀리기 때문이다. REQ-IF-001 완료조건("페이지 이동 중 동일 ID 중복·누락이 없다")은 이
        문제를 명시적으로 요구하므로, `/activities`의 기존 계약(page/page_size, FE SDK가 이미
        코드젠으로 소비 중, docs/sdk.md 참고)은 건드리지 않고 새 커서 기반 메서드/엔드포인트를
        추가했다.

        **커서 설계**: 정렬/커서 키를 `last_seen_at`이 아니라 불변 필드인 Mongo `_id`로 고정한다.
        `_id`(ObjectId)는 문서가 생성될 때 한 번 정해지면 재수집으로 갱신되는 `last_seen_at`과
        달리 절대 바뀌지 않고, 새로 삽입되는 문서는 타임스탬프 기반이라 항상 기존 문서보다 큰
        값을 받는다(단조 증가). `_id` 내림차순으로 정렬하고 커서를 "이 페이지 마지막 문서의
        `_id`"로 삼아 다음 페이지를 `_id < cursor` 조건으로 조회하면:
        - 이미 반환한 구간(`_id >= cursor`)에는 순회 도중 새 문서가 끼어들 수 없다(새 문서의
          `_id`는 항상 더 크므로 이미 지나간 구간보다 앞쪽에 생긴다) — 중복이 생기지 않는다.
        - 아직 반환하지 않은 구간에 새 문서가 생겨도, 그 문서는 자기 `_id` 순서에 맞는 페이지에서
          정확히 한 번만 나타난다 — 누락되지 않는다.
        - 이미 반환된 문서가 순회 도중 삭제돼도 그 문서의 자리만 비고 다른 문서의 순서에는 영향이
          없다(skip 기반과 달리 상대 위치가 아니라 절대 키 비교이므로).

        `keyword`가 있으면 관련도(textScore) 정렬 대신에도 `_id` 정렬을 그대로 유지한다 —
        위 커서 안정성이 "정렬 키가 절대 안 바뀐다"는 성질에 의존하는데, 검색어별 관련도 점수는
        커서로 쓸 수 없는 값이기 때문이다(첫 페이지 관련도 정렬이 필요하면 기존
        `find_many(keyword=...)`의 오프셋 경로를 쓴다 — 두 API가 서로 다른 사용 목적을 가진다).
        """
        query = self._build_filter_query(
            source=source,
            category=category,
            period_status=period_status,
            region=region,
            publish_status=publish_status,
            include_merged=include_merged,
            include_unpublished=include_unpublished,
        )
        if eligibility_field:
            # REQ-IF-001 "eligibility filters" — REQ-F-017~019(자격조건 판정 엔진)의 몫인
            # "이 사용자가 이 공고에 지원 가능한가" 평가는 하지 않는다. 여기서는 구조화된
            # eligibility_rule 안에 이 필드 유형(예: "age"/"region")에 대한 조건이 존재하는
            # 공고만 걸러내는 얕은 필터다 — groups는 배열의 배열(그룹 목록 안에 conditions
            # 목록)이라 Mongo가 점(dot) 표기로 중첩 배열을 자동으로 평탄화해 매칭한다.
            query["eligibility_rule.groups.conditions.field"] = eligibility_field
        if deadline_before or deadline_after:
            # REQ-IF-001 "deadline filter" — REQ-F-015가 이미 채워둔 period_end(ISO 날짜 문자열,
            # YYYY-MM-DD)를 그대로 재사용한다. 문자열이지만 ISO 8601 날짜 형식은 사전순 비교가
            # 곧 날짜순 비교와 같으므로 별도 파싱 없이 $lte/$gte로 비교 가능하다.
            deadline_clause: dict = {}
            if deadline_before:
                deadline_clause["$lte"] = deadline_before
            if deadline_after:
                deadline_clause["$gte"] = deadline_after
            query["period_end"] = deadline_clause
        if keyword:
            query = self._apply_keyword_clause(query, keyword)
        if cursor:
            if not ObjectId.is_valid(cursor):
                raise ValueError(f"invalid cursor: {cursor!r}")
            query["_id"] = {"$lt": ObjectId(cursor)}

        docs = list(self._collection.find(query).sort("_id", -1).limit(limit + 1))
        has_more = len(docs) > limit
        docs = docs[:limit]
        next_cursor = str(docs[-1]["_id"]) if has_more and docs else None
        return docs, next_cursor

    def _apply_keyword_clause(self, base_query: dict, keyword: str) -> dict:
        """`find_many_cursor()` 전용 키워드 절 조립 — `_find_many_with_keyword()`와 달리 정렬을
        `_id`로 고정해야 하므로 textScore 프로젝션/정렬은 쓰지 않고, "매치 여부"만 필요한
        쿼리 딕셔너리를 반환한다. `$text`가 지원되지 않는 환경(mongomock, 또는 텍스트 인덱스가
        아직 없는 실제 Mongo)에서는 `_find_many_with_keyword()`와 동일한 정규식 폴백으로
        전환한다(같은 방어적 패턴, `_KEYWORD_REGEX_FIELDS` 필드 집합도 동일)."""
        text_query = {**base_query, "$text": {"$search": keyword}}
        try:
            self._collection.find_one(text_query)  # $text 지원 여부를 가볍게 프로브
            return text_query
        except Exception as e:  # noqa: BLE001 — mongomock $text 미지원 + 텍스트 인덱스 없는 실제 Mongo 방어
            logger.warning("$text 검색 실패(cursor 경로), 정규식 폴백으로 대체함(keyword=%r): %s", keyword, e)
            pattern = re.compile(re.escape(keyword), re.IGNORECASE)
            keyword_clause = {"$or": [{field: pattern} for field in _KEYWORD_REGEX_FIELDS]}
            return {"$and": [base_query, keyword_clause]} if base_query else keyword_clause

    def find_by_id(self, activity_id: str) -> dict | None:
        if not ObjectId.is_valid(activity_id):
            return None
        return self._collection.find_one({"_id": ObjectId(activity_id)})

    def find_by_opportunity_id(self, opportunity_id: str) -> dict | None:
        """`opportunity_id`(`f"{source}:{source_native_id}"`)로 대표 공고 문서 하나를 조회한다.

        REQ-DA-001 완료조건 "원문(raw)→대표 공고(common)→버전 관계를 조회할 수 있다"의 두 번째
        구간(raw → common)을 잇는 지점 — `RawRepository.find_by_native_id(native_id)`로 얻은
        raw 문서의 `source`+`source_native_id`로 이 opportunity_id를 그대로 계산할 수 있으므로,
        Mongo `_id`(재생성 시 값이 바뀔 수 있음)가 아니라 이 안정 식별자로 raw→common을 연결한다
        (`apply_refinement()` 등 기존 정제 배치 메서드들이 같은 키로 갱신하는 것과 동일한 원칙).
        찾는 문서가 없으면 None."""
        return self._collection.find_one({"opportunity_id": opportunity_id})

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
        "refinement_version",  # 기본값이 None이 아니라 1이라 doc.get()의 None 결과를 그대로 못 씀(REQ-F-013)
        "quality_issues",  # 기본값이 default_factory=list라 regions/tags와 같은 이유로 특수 처리(REQ-F-014)
        "publish_status",  # 기본값이 None이 아니라 "PUBLISHED"라 refinement_version과 같은 이유로 특수 처리(REQ-F-014)
        "schema_version",  # 기본값이 None이 아니라 1 — refinement_version과 동일한 이유(REQ-DA-001)
        "processing_version",  # 기본값이 None이 아니라 1 — refinement_version과 동일한 이유(REQ-DA-001)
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
        kwargs["refinement_version"] = doc.get("refinement_version") or 1
        kwargs["quality_issues"] = list(doc.get("quality_issues") or [])
        kwargs["publish_status"] = doc.get("publish_status") or PUBLISHED
        kwargs["schema_version"] = doc.get("schema_version") or 1
        kwargs["processing_version"] = doc.get("processing_version") or 1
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

    def apply_refinement_version(self, opportunity_id: str, *, content_hash: str | None, version: int) -> bool:
        """REQ-F-013 — 이 배치 실행이 이 문서를 정제하는 데 쓴 raw `content_hash`와, 그 결과로
        정해진 `refinement_version`을 기록한다. `apply_refinement()`/`apply_category()`/
        `apply_eligibility_rule()`이 각자 자기 몫의 필드만 갱신하는 것과 별개로, 이 메서드는
        "이번 정제 사이클이 끝났다"는 표시를 한 번에 남긴다 — 세 하위 작업이 각각 다른 시점에
        끝나는 것과 무관하게 버전/해시는 한 곳에서 일관되게 관리하기 위함."""
        result = self._collection.update_one(
            {"opportunity_id": opportunity_id},
            {"$set": {"refined_from_content_hash": content_hash, "refinement_version": version}},
        )
        return result.matched_count == 1

    def apply_publish_status(self, opportunity_id: str, *, publish_status: str, quality_issues: list[str]) -> bool:
        """REQ-F-014 품질 게이트(`src/core/services/quality_gate.py`)가 REQ-F-008 정제 직후
        판정한 `publish_status`/`quality_issues`를 기존 문서에 얹는다 — `apply_refinement()`/
        `apply_category()`/`apply_eligibility_rule()`과 같은 패턴(별개 경로, opportunity_id로
        대상 조회). 대상 문서가 없으면 False를 반환하고 아무것도 하지 않는다.

        관리자가 수동으로 publish_status를 바꾸는 경로(REQ-F-027)는 이 메서드가 아니라
        `set_publish_status()`를 쓴다 — 정제 배치는 opportunity_id로, 관리 화면은 Mongo `_id`로
        대상을 찾는다는 차이가 있고, 관리자 조작은 `quality_issues`(게이트가 남긴 판정 사유)를
        함께 덮어쓰지 않는다(아래 `set_publish_status()` docstring 참고)."""
        result = self._collection.update_one(
            {"opportunity_id": opportunity_id},
            {"$set": {"publish_status": publish_status, "quality_issues": quality_issues}},
        )
        return result.matched_count == 1

    def set_publish_status(self, activity_id: str, *, publish_status: str) -> bool:
        """REQ-F-027 — 관리자 품질 검토 화면이 Mongo `_id`(`activity_id`)로 지정한 문서의
        `publish_status`를 직접 덮어쓴다. `apply_publish_status()`(정제 배치 전용, opportunity_id
        기준)와 별개 경로다 — 관리자는 활동을 `GET /activities/{activity_id}`와 동일한 `_id`로
        다루므로 여기서도 그 키를 그대로 쓴다.

        `quality_issues`는 건드리지 않는다 — 그 값은 품질 게이트가 왜 REVIEW_REQUIRED로 판정했는지
        보여주는 감사 기록이라, 관리자가 상태만 바꾼다고 사유 자체가 사라지면 안 된다(예:
        REVIEW_REQUIRED -> PUBLISHED로 승인해도 "원래 low_confidence였다"는 이력은 남아야 나중에
        검토 품질을 되짚어볼 수 있다). 대상 문서가 없으면(또는 `activity_id`가 유효한 ObjectId가
        아니면) False를 반환하고 아무것도 하지 않는다."""
        if not ObjectId.is_valid(activity_id):
            return False
        result = self._collection.update_one(
            {"_id": ObjectId(activity_id)},
            {"$set": {"publish_status": publish_status}},
        )
        return result.matched_count == 1

    def _resolve_merge_root(self, opportunity_id: str) -> dict | None:
        """`merged_into` 체인을 따라가 더 이상 흡수된 곳이 없는 최종(root) 문서를 반환한다.
        `merge_documents()`가 이미 다른 문서에 흡수된 opportunity_id를 primary로 다시 쓰려는
        경우(연쇄 병합) 방지에 쓴다 — `seen`으로 순환 참조(데이터 오류로 생길 수 있는 사이클)도
        방어한다."""
        doc = self._collection.find_one({"opportunity_id": opportunity_id})
        seen: set[str] = set()
        while doc is not None and doc.get("merged_into") and doc["opportunity_id"] not in seen:
            seen.add(doc["opportunity_id"])
            doc = self._collection.find_one({"opportunity_id": doc["merged_into"]})
        return doc

    def merge_documents(self, primary_opportunity_id: str, duplicate_opportunity_id: str, *, confidence: float) -> bool:
        """REQ-F-012 — `duplicate_opportunity_id` 문서를 `primary_opportunity_id` 문서에
        흡수시킨다: (1) duplicate에 `merged_into`/`merge_confidence`/`merged_at`을 채우고,
        (2) primary의 `also_available_on`에 duplicate의 `CrossSourceRef`를 추가한다(이미
        있으면 중복 추가하지 않음). 둘 다 성공해야 `True` — 어느 한쪽 문서를 못 찾으면 `False`를
        반환하고 나머지 한쪽도 건드리지 않는다(둘 다 존재하는지 먼저 확인 후 진행).

        **연쇄 병합 방지**: 넘겨받은 두 id를 그대로 쓰지 않고 `_resolve_merge_root()`로 각각의
        최종 root를 먼저 구한다 — 한 배치 실행 안에서 여러 후보를 순차 적용하다 보면(예:
        (a,b) 적용 후 b가 이미 a에 흡수된 상태에서 (b,c) 후보를 나중에 적용하는 경우), primary로
        지정된 문서가 그새 다른 문서에 흡수돼 있을 수 있다 — 그걸 무시하고 그대로 진행하면
        "흡수된 문서가 또 다른 문서의 primary가 되는" 연쇄가 생겨 원복이 꼬인다(서브에이전트
        검수에서 실제로 재현됨). root끼리 이미 같으면(둘 다 결국 같은 문서에 흡수돼 있으면)
        더 할 일이 없으므로 그대로 성공 처리한다."""
        primary_doc = self._resolve_merge_root(primary_opportunity_id)
        duplicate_doc = self._resolve_merge_root(duplicate_opportunity_id)
        if duplicate_doc is None or primary_doc is None:
            return False
        if primary_doc["opportunity_id"] == duplicate_doc["opportunity_id"]:
            return True  # 이미 같은 root로 병합돼 있음 — idempotent 성공 처리

        primary_opportunity_id = primary_doc["opportunity_id"]
        duplicate_opportunity_id = duplicate_doc["opportunity_id"]

        now = datetime.now(timezone.utc)
        self._collection.update_one(
            {"opportunity_id": duplicate_opportunity_id},
            {"$set": {"merged_into": primary_opportunity_id, "merge_confidence": confidence, "merged_at": now}},
        )
        cross_ref = {
            "source": duplicate_doc["source"],
            "source_native_id": duplicate_doc["source_native_id"],
            "detail_url": duplicate_doc.get("detail_url"),
        }
        already_linked = any(
            ref.get("source") == cross_ref["source"] and ref.get("source_native_id") == cross_ref["source_native_id"]
            for ref in (primary_doc.get("also_available_on") or [])
        )
        if not already_linked:
            self._collection.update_one(
                {"opportunity_id": primary_opportunity_id}, {"$push": {"also_available_on": cross_ref}}
            )
        return True

    def unmerge_document(self, duplicate_opportunity_id: str) -> bool:
        """REQ-F-012 — `merge_documents()`의 역연산(관리자용 원복). `duplicate_opportunity_id`
        문서가 실제로 병합돼 있지 않으면(`merged_into`가 없으면) `False`를 반환한다."""
        duplicate_doc = self._collection.find_one({"opportunity_id": duplicate_opportunity_id})
        if duplicate_doc is None or not duplicate_doc.get("merged_into"):
            return False

        primary_opportunity_id = duplicate_doc["merged_into"]
        self._collection.update_one(
            {"opportunity_id": primary_opportunity_id},
            {
                "$pull": {
                    "also_available_on": {
                        "source": duplicate_doc["source"],
                        "source_native_id": duplicate_doc["source_native_id"],
                    }
                }
            },
        )
        self._collection.update_one(
            {"opportunity_id": duplicate_opportunity_id},
            {"$set": {"merged_into": None, "merge_confidence": None, "merged_at": None}},
        )
        return True

    def find_many_typed(
        self,
        *,
        source: str | None = None,
        category: str | None = None,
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
            period_status=period_status,
            region=region,
            keyword=keyword,
            publish_status=publish_status,
            include_merged=include_merged,
            include_unpublished=include_unpublished,
            skip=skip,
            limit=limit,
        )
        return [self._to_dto(doc) for doc in docs], total

    def find_by_id_typed(self, activity_id: str) -> CommonActivity | None:
        doc = self.find_by_id(activity_id)
        if doc is None:
            return None
        return self._to_dto(doc)

    def find_by_opportunity_id_typed(self, opportunity_id: str) -> CommonActivity | None:
        doc = self.find_by_opportunity_id(opportunity_id)
        if doc is None:
            return None
        return self._to_dto(doc)
