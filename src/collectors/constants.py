"""
collector 계층의 **고정 상수** 단일 출처 — 운영 중에 바꿀 일이 없는 값만 둔다.

역할/범위: 여기 있는 값은 "외부 규격이나 물리적 사실이라 환경마다 달라질 수 없는 것"이다
(한국 표준시 오프셋, 외부 OpenAPI가 정한 페이지 크기 상한 등). 반대로 재시도 횟수·간격,
HTTP 타임아웃, 요청 사이 대기처럼 운영 중 조정되어야 하는 값은 여기가 아니라
`Settings`(`src/shared/config/settings.py`)에 두고 `src/collectors/http.py`가 읽는다 —
"고정값이면 여기, 조정값이면 Settings"가 두 파일을 가르는 기준이다.
"""

from datetime import timedelta, timezone

# 한국 표준시(UTC+9). 수집 대상이 전부 국내 서비스라 "오늘"의 기준은 항상 KST다.
# 이 저장소에서 KST를 정의하는 유일한 지점 — `src/collectors/base.py`와
# `src/collectors/period.py`는 여기서 import해 쓴다.
KST = timezone(timedelta(hours=9))

# 정부 OpenAPI(복지로·온통청년)의 목록 조회 1페이지당 건수. 두 API 모두 100건이 상한이라
# 더 키워도 응답이 늘지 않는다 — 외부 규격에 고정된 값이므로 설정값이 아니다.
OPEN_API_PAGE_SIZE = 100

# 전체 조회(fetch_all) 페이지네이션 루프의 안전장치. totalCount가 비정상적으로 크거나
# 응답이 같은 페이지를 반복해도 무한 루프에 빠지지 않도록 페이지 수 상한을 둔다.
OPEN_API_MAX_PAGES = 50
