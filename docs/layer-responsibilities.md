# FastAPI 레이어 책임 분리 표준

> **이 문서의 역할/범위**: `src/api/` 안에서 코드를 어느 레이어(router/service/repository/schema/
> core)에 둘지, 각 레이어가 무엇을 알고 몰라도 되는지를 정의한다. 폴더 자체의 위치는
> [`directory-structure.md`](./directory-structure.md), 예외/로깅 규칙은
> [`error-handling-and-logging.md`](./error-handling-and-logging.md)를 본다. service가
> repository의 **구체 클래스가 아니라 추상 인터페이스**에 의존하도록 하는 `core/ports/` 패턴의
> 설계 근거는 [`architecture.md`](./architecture.md)를 본다(이 문서는 "어느 레이어에 무엇을
> 두는가"만 다루고, "왜 인터페이스로 분리하는가"는 그쪽이 단일 진실이다).
>
> **최종 갱신**: 2026-09-18(core/ports/ 의존성 역전 패턴 반영)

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
# src/api/deps.py — 여기(조립 지점)만 구체 클래스(src/infra/repositories/*)를 안다
def get_activity_repository(db: Database = Depends(get_db)) -> ActivityRepository:
    return ActivityRepository(db)

def get_activity_service(
    repository: ActivityRepository = Depends(get_activity_repository),
) -> ActivityService:
    return ActivityService(repository)

# src/api/services/activity_service.py — 서비스 자신은 Port(추상 인터페이스)만 안다
class ActivityService:
    def __init__(self, repository: ActivityRepositoryPort):
        self._repository = repository
```

`deps.py`는 여전히 구체 클래스를 import/생성하는 **유일한 지점**이다 — `ActivityRepository`가
`ActivityRepositoryPort`의 메서드 시그니처를 구조적으로 만족하므로(`typing.Protocol`, 명시적 상속
불필요) `get_activity_service()`가 넘기는 인스턴스가 그대로 타입 체크를 통과한다. 런타임 동작은
전혀 바뀌지 않는다 — mypy가 서비스 코드를 구체 클래스가 아니라 추상 계약에 대해 검사하게 되는
것만 바뀐다(`architecture.md` "Port 패턴" 절 참고).

## 하드 규칙: 라우터 파일에 pydantic 모델을 인라인으로 정의하지 않는다

`src/api/routers/*.py`의 모든 요청/응답 pydantic `BaseModel`은 예외 없이 `src/api/schemas/<domain>.py`에
둔다 — 라우터 파일 안에서 `class Foo(BaseModel): ...`처럼 새로 정의하는 것은 금지다. 마찬가지로
엔드포인트 함수가 타입이 없는 `dict`를 그대로 반환하는 것도 금지다 — `response_model`과 반환 타입
애너테이션 모두 `src/api/schemas/`의 named 모델이어야 한다("관찰된 패턴"이 아니라 지켜야 하는
규칙이다 — `dashboard.py`/`metrics.py`가 한동안 이 규칙에서 벗어나 있었던 경위는
`logs/layer-responsibilities.md` 2026-09-18 항목 참고). 이 규칙은
`scripts/check_router_schema_separation.py`(CI `test` 잡에 배선됨)가 `ast`로 파싱해 자동으로
검사한다 — 라우터 파일에 `BaseModel` 서브클래스 정의가 있으면 CI가 실패한다.

## 레이어별 책임표

| 레이어 | 위치 | 아는 것 | 모르는 것(= import 금지) | 실제 예시 |
|---|---|---|---|---|
| **router** | `src/api/routers/*.py` | HTTP 경로, 쿼리/바디 파싱, 상태코드. 도메인 예외(`AppError` 서브클래스)는 잡지 않고 그대로 전파시킨다 — 중앙 핸들러(`src/api/errors.py`, `docs/error-handling-and-logging.md` §2-1)가 변환한다 | MongoDB 쿼리 문법 | `activities.py`의 `list_activities()` |
| **service** | `src/api/services/*.py` | 비즈니스 규칙(페이지 크기 상한 등), 도메인 예외 정의. repository는 **`src/core/ports/*.py`의 Protocol 타입**으로만 안다(구체 MongoDB 클래스는 모른다 — `architecture.md` 참고) | `fastapi`(HTTPException/Request/Response 등), pymongo 쿼리 문법, `src/infra/repositories/*`의 구체 클래스 | `ActivityService.__init__(self, repository: ActivityRepositoryPort)`가 `MAX_PAGE_SIZE`를 강제 |
| **port** | `src/core/ports/*.py` | service가 실제로 호출하는 repository 메서드의 시그니처(추상, `typing.Protocol`) | 구체 구현(MongoDB 등), 비즈니스 규칙 | `ActivityRepositoryPort.find_many()` |
| **repository** | `src/infra/repositories/*.py` | MongoDB 쿼리(find/upsert/delete), 인덱스 전제. 해당 `core/ports/`의 Protocol을 구조적으로 만족한다(명시적 상속 없이 덕 타이핑으로) | 비즈니스 규칙, HTTP | `ActivityRepository.upsert_one()`의 dedup 쿼리 |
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

## repository는 전부 `src/infra/repositories/`에 둔다(`src/api/repositories/`는 없음)

`ActivityRepository`와 `RawRepository`는 둘 다 `src/infra/repositories/`에 있다 — FastAPI 요청
처리 중에만 쓰이는 게 아니라 `scripts/run_collectors.py`(API 서버와 무관하게 단독 실행)도 같은
클래스로 upsert하기 때문이다. `src/api/`는 "FastAPI 서버 계층"으로 범위가 고정돼 있으므로
(`directory-structure.md` 참고) scripts가 `src.api`를 import하면 계층 경계가 흐려진다.

repository는 예외 없이 전부 `src/infra/repositories/`에 둔다 — `scripts/run_collectors.py`가
모든 도메인을 적재하는 단일 진입점이라, "API 요청 처리 중에만 쓰인다"는 조건을 만족하는
repository가 실질적으로 없기 때문이다. API 서버 전용으로만 쓰이는 조회(예: 집계/검색 전용 뷰)가
실제로 생기면 그때 `src/api/repositories/`를 다시 둘지 논의한다.

## 새 컬렉션을 만들 때는 인덱스 필요성을 그 자리에서 검토한다

새 repository가 새 MongoDB 컬렉션을 처음 만드는 시점(예: `CrawlJobRepository`의 `crawl_jobs`)에는,
"이 컬렉션을 무엇으로 조회할 것인가"를 먼저 따져 필요한 인덱스를 `__init__`에서 바로 갖춘다
(`RawRepository._ensure_indexes()`, `CrawlJobRepository._ensure_indexes()` 참고 — `ActivityRepository`는
`src/api/core/db.py`의 중앙 `ensure_indexes()`에 등록하는 방식). 지금 당장 조회량이 적어도, 나중에
"인덱스가 원래 없었다"는 걸 알아채기 어렵다(에러도 테스트 실패도 없이 그냥 느려질 뿐) — 컬렉션을
만드는 시점이 가장 놓치기 쉬우면서 동시에 고치기 가장 쉬운 시점이다.

## 신규 도메인(예: `job`, `government-policy` 전용 API)을 추가할 때

같은 패턴을 반복한다 — `schemas/job.py`, `src/infra/repositories/job_repository.py`,
`services/job_service.py`, `routers/jobs.py`, 그리고 `deps.py`에 provider 함수 추가. 기존
`activity` 관련 파일을 그대로 복제해 이름만 바꾸는 것이 가장 빠르고 실수가 적다(패턴 통일이
목적이므로 창의적으로 다르게 짜지 않는다).

## 예외: `CrawlJobService`는 `Database`를 직접 들고 있다

`/crawl-jobs`(수동 크롤링 트리거 API, `docs/collector-integration.md` §6 참고)의
`CrawlJobService`(`src/api/services/crawl_job_service.py`)는 다른 서비스와 달리 생성자에서
`Database` 핸들을 그대로 받아 저장해둔다. 이유: 실행할 소스가 요청 시점에야 정해지고(단일 소스
또는 "all"), `src/core/services/crawl_runner.py`의 `run_source()`/`run_all()`이 소스별로
RawRepository/ActivityRepository를 그때그때 동적으로 만들기 때문에 미리 특정 repository 하나를
주입받는 기존 패턴이 맞지 않는다. `CrawlJobService`는 그 db 핸들을 `crawl_runner` 함수에 그대로
전달만 할 뿐 직접 pymongo 쿼리를 작성하지 않으므로("쿼리는 repository에만" 원칙은 유지),
작업 상태 자체의 CRUD는 여전히 `CrawlJobRepository`에 위임한다. 다른 신규 서비스를 만들 때 이
예외를 기본값으로 삼지 않는다 — 실행 대상 repository가 요청 시점까지 정해지지 않는 이런 오케스트레이션
성격의 서비스에서만 쓴다.
