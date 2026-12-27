"""
`/activities` 라우터(`src/api/routers/activities.py`)의 쿼리 파라미터 선언 — `Annotated` 타입 별칭.

역할/범위: 각 별칭은 `Annotated[<타입>, Query(<설명/제약>)]`이다 — 라우터 핸들러 시그니처에서
`source: SourceQuery = None`처럼 이름과 기본값만 쓰고, OpenAPI 설명·검증 제약(`ge`/`le`)은 여기서
한 번만 정의한다. 기본값은 FastAPI 규칙상 `Annotated` 안의 `Query()`에 둘 수 없어 핸들러 시그니처에
남는다. 파라미터 이름(=쿼리 문자열 키)도 핸들러 인자 이름으로 정해지므로 이 모듈은 이름을 바꾸지
않는다 — 이 별칭을 바꾸면 openapi.json(과 FE SDK 코드젠 결과)이 함께 바뀐다.

여러 엔드포인트가 같은 설명·제약을 공유하면 별칭 하나를 같이 쓰고(`CategoryQuery`, `PageQuery`),
같은 이름이라도 엔드포인트마다 설명이 다르면 별칭을 나눈다(`include_unpublished`).
"""

from typing import Annotated

from fastapi import Query
from pydantic import Field

from src.core.services.collection.taxonomy import RULES, MainCategory

MainCategoryQuery = Annotated[MainCategory | None, Query(description="탐색 대분류")]
SubCode = Annotated[str, Field(pattern="^(" + "|".join(RULES) + ")$")]
SubCategoriesQuery = Annotated[
    list[SubCode] | None,
    Query(description="중분류 코드 반복 지정 시 하나 이상 일치", max_length=len(RULES)),
]

# --- 공통(목록·검토 큐·검색이 공유) ---

CategoryQuery = Annotated[
    str | None, Query(description="예: 'contest', 'youth-policy'(8종 카테고리 체계)")
]

PageQuery = Annotated[int, Query(ge=1)]

PageSizeQuery = Annotated[int, Query(ge=1, le=100)]

# --- GET /activities (오프셋 목록) ---

SourceQuery = Annotated[str | None, Query(description="예: 'linkareer', 'bokjiro'")]

PeriodStatusQuery = Annotated[
    str | None, Query(description="ongoing | upcoming | always_open | unknown")
]

IncludeMergedQuery = Annotated[
    bool,
    Query(
        description=(
            "기본값 False는 다른 문서에 흡수된 복제본을 목록에서 숨긴다(병합의 목적). "
            "True로 주면 복제본까지 전부 보여준다(운영자가 병합 현황을 점검하거나 원복 대상을 "
            "찾을 때 사용 — 기존 API 소비자 입장에서는 동작 변화 없음, 기본값이 False라 명시적으로 "
            "켜야만 보임)."
        ),
    ),
]

ListIncludeUnpublishedQuery = Annotated[
    bool,
    Query(
        description=(
            "기본값 False는 publish_status가 PUBLISHED인 문서만 보여준다(정제 신뢰도가 "
            "임계값 미만이거나 정제할 원문이 없어 REVIEW_REQUIRED로 표시된 문서, 관리자가 수동으로 "
            "HIDDEN 지정한 문서는 숨김). **동작 변경 주의**: 정제 배치가 실행된 이후에는 이 필터로 "
            "GET /activities의 노출 건수가 이전보다 줄어들 수 있다(REVIEW_REQUIRED 판정을 받은 "
            "문서만큼). True로 주면 관리자가 전체(REVIEW_REQUIRED/HIDDEN 포함)를 본다."
        ),
    ),
]

# --- GET /activities/search (커서 검색) ---

BrowseKeywordQuery = Annotated[
    str | None, Query(max_length=100, description="제목·기관·요약 부분 일치")
]

SearchTextQuery = Annotated[
    str | None, Query(description="검색어 — 제목/기관명/요약 대상(검색용 텍스트 색인 사용)")
]

RegionQuery = Annotated[str | None, Query(description="표준 지역 코드, 예: 'SEOUL'")]

DeadlineBeforeQuery = Annotated[
    str | None, Query(description="ISO 날짜(YYYY-MM-DD) — 이 날짜 이전(포함)에 마감하는 공고만")
]

DeadlineAfterQuery = Annotated[
    str | None, Query(description="ISO 날짜(YYYY-MM-DD) — 이 날짜 이후(포함)에 마감하는 공고만")
]

EligibilityQuery = Annotated[
    str | None,
    Query(
        description=(
            "자격조건 필드 유형(age|region|education|employment|income|date) — 해당 "
            "유형의 구조화된 조건을 가진 공고만 걸러낸다. 실제 자격 충족 여부 판정은 "
            "이 API의 범위가 아니다."
        ),
    ),
]

SearchIncludeUnpublishedQuery = Annotated[
    bool,
    Query(description="기본값 False는 PUBLISHED만 노출한다. True(미게시 문서 포함)는 관리자 전용."),
]

CursorQuery = Annotated[
    str | None, Query(description="이전 응답의 next_cursor 값. 없으면 첫 페이지.")
]

LimitQuery = Annotated[int, Query(ge=1, le=100)]
