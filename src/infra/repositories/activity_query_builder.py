"""
`common_activities` 조회 조건(Mongo 쿼리 dict)을 조립하는 순수 함수 모음.

역할/범위: 이 파일은 DB에 접근하지 않는다 — 파이썬 값을 받아 쿼리 dict를 돌려주기만 한다.
실행(count/find/정렬/페이지네이션)은 `activity_search_repository.py`가, 그 결과의 dataclass
변환은 `activity_dto_mapper.py`가 맡는다. 조회 경로가 여럿(오프셋 목록, 키워드 검색, 커서 검색)
이어도 필터 해석 규칙은 여기 한 곳에만 있어야, 경로를 추가할 때 같은 조건이 서로 다르게 복제되지
않는다.

DB를 안 쓰므로 이 파일의 함수들은 Mongo 없이 단위 테스트할 수 있다(쿼리 dict 자체를 비교).
"""

from __future__ import annotations

import re
from datetime import date

from src.core.services.activity_period import EXPIRED, today_kst
from src.core.services.refinement.quality_gate import PUBLISHED
from src.core.types.persistence.keyword_search import KEYWORD_SEARCH_FIELDS

# 구조화된 자격조건 안에서 "이 필드 유형에 대한 조건이 존재하는가"를 보는 경로. groups는 배열의
# 배열(그룹 목록 안에 conditions 목록)이지만 Mongo가 점 표기로 중첩 배열을 평탄화해 매칭한다.
ELIGIBILITY_FIELD_PATH = "eligibility_rule.groups.conditions.field"


def build_filter_query(
    *,
    source: str | None = None,
    category: str | None = None,
    main_category: str | None = None,
    sub_categories: list[str] | None = None,
    period_status: str | None = None,
    region: str | None = None,
    publish_status: str | None = None,
    include_merged: bool = False,
    include_unpublished: bool = False,
) -> dict:
    """목록·검색 경로가 공유하는 기본 필터 조건을 조립한다."""
    query: dict = {}
    if source:
        query["source"] = source
    if main_category:
        query["main_category"] = main_category
    if sub_categories:
        query["sub_categories"] = {"$in": sub_categories}
    if category:
        query["category"] = category
    if period_status:
        query.update(build_period_status_clause(period_status, today_kst()))
    if region:
        # regions는 배열 필드라 스칼라 값과 비교하면 Mongo가 자동으로 "배열이 이 값을 포함하는지"로
        # 해석한다.
        query["regions"] = region
    if not include_merged:
        # 다른 문서에 흡수된 복제본은 기본적으로 목록에서 숨긴다(병합의 목적 자체가 "여러 소스의
        # 같은 활동을 하나로 보여주는 것"이므로). 관리자가 병합 현황을 보거나 원복 대상을 찾을
        # 때만 include_merged=True로 전체를 본다.
        query["merged_into"] = None
    if publish_status:
        # 관리자 품질 검토 화면이 publish_status로 직접 필터링할 때 쓴다. 명시적으로 값을 지정한
        # 경우이므로 아래 include_unpublished 기반 기본 노출 규칙(필드가 없는 레거시 문서 포함)은
        # 적용하지 않는다 — "REVIEW_REQUIRED만 보고 싶다"는 요청에 레거시 문서까지 섞이면 안 된다.
        query["publish_status"] = publish_status
    elif not include_unpublished:
        query["source_unavailable"] = {"$ne": True}
        # 일반 조회·검색은 공개 문서만 노출한다. 단, `publish_status` 필드 자체가 없는 레거시
        # 문서(이 필드가 추가되기 전에 저장됐거나 정제 배치를 아직 한 번도 안 거친 문서)까지
        # 숨기면 안 된다 — "정보가 없다"를 "품질이 나쁘다"로 취급하지 않는다는 원칙
        # (`src/core/services/refinement/quality_gate.py`, `CommonActivity.publish_status`의 기본값과 동일한
        # 논리). $exists: False로 그 경우를 명시적으로 함께 포함시킨다.
        query["$or"] = [{"publish_status": PUBLISHED}, {"publish_status": {"$exists": False}}]
    return query


def build_period_status_clause(period_status: str, today: date) -> dict:
    """읽는 날 기준의 기간 상태로 거르는 조건(`activity_period.current_period_status`와 같은 판정).

    `$or`를 쓰지 않는다. 공개 여부와 키워드 조건이 같은 자리를 쓰므로 서로를 덮는다.
    """
    ended = {"$gt": "", "$lt": today.isoformat()}
    if period_status == EXPIRED:
        return {"$nor": [{"period_status": {"$ne": EXPIRED}, "period_end": {"$not": ended}}]}
    return {"period_status": period_status, "$nor": [{"period_end": ended}]}


def build_deadline_clause(deadline_before: str | None, deadline_after: str | None) -> dict | None:
    """마감일 범위 조건. 둘 다 없으면 None(조건을 걸지 않음).

    `period_end`는 ISO 8601 날짜 문자열(YYYY-MM-DD)이라 사전순 비교가 곧 날짜순 비교와 같다 —
    별도 파싱 없이 $lte/$gte로 비교한다.
    """
    if not deadline_before and not deadline_after:
        return None
    clause: dict = {}
    if deadline_before:
        clause["$lte"] = deadline_before
    if deadline_after:
        clause["$gte"] = deadline_after
    return clause


def build_text_query(base_query: dict, keyword: str) -> dict:
    """`$text` 인덱스를 타는 키워드 쿼리."""
    return {**base_query, "$text": {"$search": keyword}}


def build_regex_query(base_query: dict, keyword: str) -> dict:
    """`$text`를 못 쓰는 환경에서 쓰는 폴백 쿼리 — `$text` 인덱스와 같은 필드 집합
    (`KEYWORD_SEARCH_FIELDS`)에 대해 대소문자 무시 부분 일치를 건다.

    `base_query`가 이미 자체 `$or`(기본 노출 규칙)를 가질 수 있으므로 새 `$or`를 그냥 덧붙이면
    딕셔너리 키가 덮어써진다 — `$and`로 두 조건을 함께 묶어 그 충돌을 피한다.
    """
    pattern = re.compile(re.escape(keyword), re.IGNORECASE)
    keyword_clause = {"$or": [{field: pattern} for field in KEYWORD_SEARCH_FIELDS]}
    return {"$and": [base_query, keyword_clause]} if base_query else keyword_clause
