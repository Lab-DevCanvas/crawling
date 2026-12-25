"""
`common_activities` 조회 실행 — 오프셋 목록, 키워드 검색, 커서 페이지네이션.

역할/범위: 쿼리 dict를 실제 컬렉션에 실행하고(정렬·skip/limit·count) 문서 목록을 돌려준다.
어떤 조건으로 거를지는 `activity_query_builder.py`가 정하고, 결과를 dataclass로 바꾸는 일은
`activity_dto_mapper.py`가 한다 — 이 파일은 "어떻게 훑을 것인가"만 책임진다.

키워드 검색은 MongoDB 네이티브 `$text` 인덱스(`src/infra/db.py`의 `idx_text_search`)를 먼저
시도하고, 그 인덱스가 아직 없거나 드라이버가 `$text`를 지원하지 않으면(테스트가 쓰는 가짜
드라이버) 정규식 부분 일치로 폴백한다. 폴백은 조회 한 번을 실패로 끝내지 않고 그 자리에서
대체 경로로 계속 서비스하기 위한 것이다 — 데이터가 유실되거나 색인에서 누락되는 상황이 아니다.
"""

from __future__ import annotations

import logging
from datetime import date

from bson import ObjectId
from pymongo.collection import Collection

from src.core.services.activity_period import EXPIRED
from src.infra.repositories.activity_query_builder import (
    ELIGIBILITY_FIELD_PATH,
    build_deadline_clause,
    build_filter_query,
    build_regex_query,
    build_text_query,
)

logger = logging.getLogger("taco_infocroll.api")

#: 검색 목차가 읽는 필드 — 조건 판정(`search_policy.matches`)이 보는 것과 색인할 글이다.
CATALOG_FIELDS = (
    "title",
    "organization.name",
    "summary",
    "eligibility_description",
    "category",
    "regions",
    "status",
    "publish_status",
    "merged_into",
    "source_unavailable",
    "period_start",
    "period_end",
    "period_status",
    "benefits.amount_krw",
)


class ActivitySearchRepository:
    """조회 전용 — 쓰기 메서드는 두지 않는다(쓰기는 `ActivityRepository` 및 그 협력자들)."""

    def __init__(self, collection: Collection):
        self._collection = collection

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
        """오프셋 페이지네이션 목록 조회. `keyword`가 있으면 키워드 검색 경로로 넘어간다 —
        나머지 필터는 키워드 유무와 무관하게 동일하게 적용된다."""
        query = build_filter_query(
            source=source,
            category=category,
            main_category=main_category,
            sub_categories=sub_categories,
            period_status=period_status,
            region=region,
            publish_status=publish_status,
            include_merged=include_merged,
            include_unpublished=include_unpublished,
        )
        if keyword:
            return self._find_many_with_keyword(
                query, keyword, skip=skip, limit=limit, match=keyword_match
            )

        total = self._collection.count_documents(query)
        cursor = self._collection.find(query).sort("last_seen_at", -1).skip(skip).limit(limit)
        return list(cursor), total

    def _find_many_with_keyword(
        self, base_query: dict, keyword: str, *, skip: int, limit: int, match: str = "text"
    ) -> tuple[list[dict], int]:
        """`$text` 검색 — 성공하면 관련도 점수(textScore)로 정렬해 반환하고, 실패하면 정규식
        폴백으로 전환한다(폴백 정렬은 관련도 개념이 없어 `last_seen_at` 내림차순).

        `match="substring"`이면 전문 검색을 **시도하지 않고** 부분 일치로 간다. 폴백으로만
        닿을 수 있던 경로를 고를 수 있게 한 것이고, 이유는 한국어다 — 전문 색인은 조사가 붙은
        낱말을 다른 토큰으로 보므로 원문의 "장학금을"이 질의 "장학금"과 맞지 않는다. 대가는
        둘이다: 관련도 순위가 없어(최신순) 순위 합성에 들어가는 신호가 달라지고, 대소문자를
        무시하는 정규식은 색인을 타지 못해 질의마다 전체를 훑는다.
        """
        if match == "substring":
            return self._find_many_by_substring(base_query, keyword, skip=skip, limit=limit)
        if match != "text":
            raise ValueError(f"모르는 낱말 일치 방식 '{match}' — 'text' 또는 'substring'")
        text_query = build_text_query(base_query, keyword)
        try:
            total = self._collection.count_documents(text_query)
            cursor = (
                self._collection.find(text_query, {"_search_score": {"$meta": "textScore"}})
                .sort([("_search_score", {"$meta": "textScore"})])
                .skip(skip)
                .limit(limit)
            )
            return list(cursor), total
        except Exception as e:  # noqa: BLE001 — $text 미지원 드라이버와 텍스트 인덱스가 아직 없는
            # 실제 Mongo를 함께 방어한다(어느 쪽이든 폴백 결과는 동일하다).
            logger.warning("$text 검색 실패, 정규식 폴백으로 대체함: %s", type(e).__name__)
            return self._find_many_by_substring(base_query, keyword, skip=skip, limit=limit)

    def _find_many_by_substring(
        self, base_query: dict, keyword: str, *, skip: int, limit: int
    ) -> tuple[list[dict], int]:
        """부분 일치 경로. 전문 검색이 안 되는 환경의 폴백이자, 선언이 고를 수 있는 전략이다."""
        regex_query = build_regex_query(base_query, keyword)
        total = self._collection.count_documents(regex_query)
        cursor = self._collection.find(regex_query).sort("last_seen_at", -1).skip(skip).limit(limit)
        return list(cursor), total

    def open_postings(self, today: date) -> list[dict]:
        """모집 중인 공개 공고의 검색용 필드. 본문·자격 규칙은 싣지 않아 전체를 한 번에 읽는다."""
        query = build_filter_query()
        query["status"] = {"$nin": ["CLOSED", "CANCELLED"]}
        # 마감일이 있으면 그 날짜가, 없으면 기간 상태가 말한다(`search_policy.is_closed`와 같은 판정).
        query["$nor"] = [
            {"period_end": {"$gt": "", "$lt": today.isoformat()}},
            {"period_end": {"$in": [None, ""]}, "period_status": EXPIRED},
        ]
        return list(self._collection.find(query, dict.fromkeys(CATALOG_FIELDS, 1)))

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
        """커서 기반 조회 — 공개 검색 API가 쓴다.

        오프셋 페이지네이션(skip/limit)은 순회 도중 문서가 삽입/삭제되면 이미 지나간 페이지의
        항목이 다음 페이지에 다시 나타나거나(중복) 아직 안 지나간 항목이 건너뛰어지는(누락)
        문제가 구조적으로 있다 — skip이 "몇 번째부터"라는 상대 위치라서 그 앞의 문서 수가 바뀌면
        같이 밀리기 때문이다. 그래서 목록 조회(`find_many()`)와 별개 메서드로 둔다.

        **커서 설계**: 정렬/커서 키를 `last_seen_at`이 아니라 불변 필드인 Mongo `_id`로 고정한다.
        `_id`(ObjectId)는 문서가 생성될 때 한 번 정해지면 재수집으로 갱신되는 `last_seen_at`과
        달리 절대 바뀌지 않고, 새로 삽입되는 문서는 타임스탬프 기반이라 항상 기존 문서보다 큰
        값을 받는다(단조 증가). `_id` 내림차순 정렬 + "이 페이지 마지막 문서의 `_id`"를 커서로
        삼아 다음 페이지를 `_id < cursor`로 조회하면:
        - 이미 반환한 구간(`_id >= cursor`)에는 순회 도중 새 문서가 끼어들 수 없다 — 중복 없음.
        - 아직 반환하지 않은 구간에 새 문서가 생겨도 자기 `_id` 순서에 맞는 페이지에서 정확히
          한 번만 나타난다 — 누락 없음.
        - 이미 반환된 문서가 삭제돼도 그 자리만 비고 다른 문서의 순서에는 영향이 없다(상대 위치가
          아니라 절대 키 비교이므로).

        `keyword`가 있어도 관련도 정렬 대신 `_id` 정렬을 유지한다 — 위 안정성이 "정렬 키가 절대
        안 바뀐다"는 성질에 의존하는데, 검색어별 관련도 점수는 커서로 쓸 수 없는 값이기 때문이다
        (첫 페이지 관련도 정렬이 필요하면 `find_many(keyword=...)`의 오프셋 경로를 쓴다).
        """
        query = build_filter_query(
            source=source,
            category=category,
            main_category=main_category,
            sub_categories=sub_categories,
            period_status=period_status,
            region=region,
            publish_status=publish_status,
            include_merged=include_merged,
            include_unpublished=include_unpublished,
        )
        if eligibility_field:
            # "이 사용자가 지원 가능한가" 판정(자격조건 판정 엔진의 몫)은 하지 않는다 — 구조화된
            # 규칙 안에 이 필드 유형(예: "age"/"region") 조건이 존재하는 공고만 걸러내는 얕은
            # 필터다.
            query[ELIGIBILITY_FIELD_PATH] = eligibility_field
        deadline_clause = build_deadline_clause(deadline_before, deadline_after)
        if deadline_clause is not None:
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
        """커서 경로 전용 키워드 절 — 정렬을 `_id`로 고정해야 하므로 textScore 프로젝션/정렬은
        쓰지 않고 "매치 여부"만 담은 쿼리 dict를 돌려준다. `$text`가 안 되는 환경에서는 오프셋
        경로와 동일한 정규식 폴백으로 전환한다(필드 집합도 같다)."""
        text_query = build_text_query(base_query, keyword)
        try:
            self._collection.find_one(text_query)  # $text 지원 여부를 가볍게 프로브
            return text_query
        except Exception as e:  # noqa: BLE001 — 오프셋 경로와 동일한 방어(미지원 드라이버 + 인덱스 부재)
            logger.warning(
                "$text 검색 실패(cursor 경로), 정규식 폴백으로 대체함: %s", type(e).__name__
            )
            return build_regex_query(base_query, keyword)
