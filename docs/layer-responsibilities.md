# FastAPI 레이어 책임 분리 표준

> **이 문서의 역할/범위**: `src/api/` 안에서 코드를 어느 레이어(router/service/repository/schema/
> core)에 둘지, 각 레이어가 무엇을 알고 몰라도 되는지를 정의한다. 폴더 자체의 위치는
> [`directory-structure.md`](./directory-structure.md), 예외/로깅 규칙은
> [`error-handling-and-logging.md`](./error-handling-and-logging.md)를 본다.
>
> **작성일**: 2026-08-24 · **최종 갱신**: 2026-08-24 · **버전**: 1.0.0

## 레이어 흐름

```text
HTTP 요청
  → router      (경로/쿼리파라미터 파싱, 상태코드 결정)
  → service     (비즈니스 규칙, 여러 repository 조합)
  → repository  (MongoDB 쿼리)
  → MongoDB
```

의존 방향은 항상 위에서 아래로만 간다 — repository가 service를 알거나, service가 router(FastAPI
객체)를 아는 역방향 의존은 만들지 않는다. `src/api/deps.py`가 `Depends()` 체인으로 이 순서를
조립한다:

```python
# src/api/deps.py
def get_activity_repository(db: Database = Depends(get_db)) -> ActivityRepository:
    return ActivityRepository(db)

def get_activity_service(
    repository: ActivityRepository = Depends(get_activity_repository),
) -> ActivityService:
    return ActivityService(repository)
```

## 레이어별 책임표

| 레이어 | 위치 | 아는 것 | 모르는 것(= import 금지) | 실제 예시 |
|---|---|---|---|---|
| **router** | `src/api/routers/*.py` | HTTP 경로, 쿼리/바디 파싱, 상태코드, `HTTPException` | MongoDB 쿼리 문법 | `activities.py`의 `list_activities()` |
| **service** | `src/api/services/*.py` | 비즈니스 규칙(페이지 크기 상한 등), 도메인 예외 정의 | `fastapi`(HTTPException/Request/Response 등), pymongo 쿼리 문법 | `ActivityService.list_activities()`가 `MAX_PAGE_SIZE`를 강제 |
| **repository** | `src/api/repositories/*.py` | MongoDB 쿼리(find/upsert/delete), 인덱스 전제 | 비즈니스 규칙, HTTP | `ActivityRepository.upsert_one()`의 dedup 쿼리 |
| **schema** | `src/api/schemas/*.py` | 요청/응답 pydantic 모델, 필드 검증 | DB 저장 형식(별개로 정의 — `mongodb-schema.md`) | `ActivityRead`, `ActivityCreate` |
| **core** | `src/api/core/*.py` | 설정(`config.py`), DB 연결(`db.py`), 로깅(`logging.py`) | 특정 도메인(activity 등)의 비즈니스 로직 | `get_settings()`, `get_db()` |

## 레이어 분리를 지키는 이유(실용적 기준)

- **테스트 용이성**: service/repository는 FastAPI 앱을 띄우지 않고도 단위 테스트 가능해야 한다.
  `fastapi`를 import하지 않는 것이 그 강제 장치다.
- **DB 교체 내성**: MongoDB 쿼리가 repository에만 있으므로, 드라이버를 바꾸거나(예: pymongo →
  motor) 쿼리를 최적화해도 router/service는 건드리지 않는다(`mongodb-schema.md` "드라이버 선택"
  절 참고).
- **라우터 비대화 방지**: 라우터에 `if/else` 비즈니스 로직이 쌓이기 시작하면 service로 옮긴다 —
  라우터 함수 하나가 파싱 3~5줄 + 서비스 호출 1줄 + 예외 변환 2~3줄을 넘어가면 신호로 본다.

## 신규 도메인(예: `job`, `government-policy` 전용 API)을 추가할 때

같은 패턴을 반복한다 — `schemas/job.py`, `repositories/job_repository.py`, `services/job_service.py`,
`routers/jobs.py`, 그리고 `deps.py`에 provider 함수 추가. 기존 `activity` 4개 파일을 그대로 복제해
이름만 바꾸는 것이 가장 빠르고 실수가 적다(패턴 통일이 목적이므로 창의적으로 다르게 짜지 않는다).
