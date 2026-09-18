"""
키워드 검색이 대상으로 삼는 `common_activities` 텍스트 필드의 단일 출처.

역할/범위: 이 목록 하나를 두 곳이 함께 본다 —
- 인덱스 정의(`src/api/core/db.py`의 `_ensure_search_indexes()`): 복합 텍스트 인덱스의 필드와
  가중치를 여기서 읽는다.
- 쿼리 조립(`src/infra/repositories/activity_query_builder.py`): `$text`가 안 되는 환경의
  정규식 폴백이 검사할 필드를 여기서 읽는다.

두 곳이 각자 필드를 하드코딩하면 "인덱스는 A/B/C를 색인하는데 폴백은 B/C만 본다" 같은 조용한
불일치가 생긴다 — 같은 상수를 참조하게 해 어긋날 여지 자체를 없앤다(어긋남을 막는 회귀 테스트는
`tests/unit/test_search_indexing.py`).

가중치는 `$text` 관련도 점수(textScore) 계산에만 쓰인다 — 제목 일치를 기관명보다, 기관명을
요약보다 높게 친다. 정규식 폴백에는 관련도 개념이 없어 필드 목록만 쓴다.
"""

KEYWORD_SEARCH_FIELD_WEIGHTS: dict[str, int] = {
    "title": 10,
    "organization.name": 5,
    "summary": 1,
}

# 선언 순서를 그대로 유지한 필드 목록(가중치가 필요 없는 쪽이 쓴다).
KEYWORD_SEARCH_FIELDS: tuple[str, ...] = tuple(KEYWORD_SEARCH_FIELD_WEIGHTS)
