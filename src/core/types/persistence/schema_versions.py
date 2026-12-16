"""
`common_activities` 문서에 기록하는 스키마·처리 파이프라인 버전 상수.

역할/범위: `CommonActivity`(같은 폴더의 `common_activity.py`)의 구조 버전과, 그 문서를 만든
수집·정규화 파이프라인의 버전을 담는다. 저장 기술(MongoDB)과 무관한 도메인 계약이라
`src/infra/repositories/`가 아니라 이 폴더에 둔다 — 쓰기 경로(upsert가 문서에 찍는 값)와 읽기
경로(값이 없는 문서를 typed 조회할 때 채우는 기본값)가 같은 상수를 보게 해, 버전을 올리면 두
경로가 함께 따라 올라간다.

- `CURRENT_SCHEMA_VERSION`: `CommonActivity`의 필드 집합이 하위호환되지 않게 바뀌면 올린다.
- `CURRENT_PROCESSING_VERSION`: 수집·정규화 로직(`src/core/services/collection/schema_mapping.py`)이 바뀌어
  "이 문서가 변경 이전/이후 어느 로직으로 만들어졌는지" 구분이 필요해지면 올린다.
"""

CURRENT_SCHEMA_VERSION = 1
CURRENT_PROCESSING_VERSION = 2
