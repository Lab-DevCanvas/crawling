"""
`src/shared/errors/` — 이 저장소 전 계층이 공유하는 예외 계약.

역할/범위: 예외 "정의"만 둔다. 예외를 HTTP 응답으로 바꾸는 일(`src/api/errors/`)이나 예외를 잡아
로그로 남기는 일(각 호출부)은 여기서 하지 않는다.

이 패키지는 `fastapi`·`pymongo` 등 어떤 프레임워크/드라이버도 import하지 않는 순수 파이썬이다 —
그래야 API 서버 없이 실행되는 `scripts/`·`src/collectors/`·`src/core/`도 같은 예외 계약을 쓸 수 있다.

구성:

| 모듈 | 담는 것 |
|---|---|
| `base.py` | `AppError`와 상태코드별 구체 서브클래스(404/400/422/409) |
| `activity.py` | 통합 활동(`common_activities`) 조회·수정 예외 |
| `raw.py` | 원본 수집 항목(`raw_*`) 조회·버전 복원 예외 |
| `crawl_job.py` | 수동 크롤링 작업(`crawl_jobs`) 예외 |
| `source_config.py` | 소스 운영 설정(`source_configs`) 예외 |
| `crawl.py` | collector 실행 예외 |
| `refinement.py` | 데이터 정제(AI 호출) 예외 |

이 `__init__.py`는 아무것도 re-export하지 않는다 — 예외 하나를 가져오는 경로가 항상 정확히 하나
(`from src.shared.errors.<도메인> import <예외>`)이게 하기 위함이다.

예외 전체 목록과 신규 예외 추가 절차는 `docs/exceptions.md`에 있다.
"""
