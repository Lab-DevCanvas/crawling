# 에러 처리 · 로깅 표준

> **이 문서의 역할/범위**: `Project/crawling` 저장소에서 예외를 어디서 잡고, 어떻게 로그를 남기는지에
> 대한 표준을 collector 계층과 API 계층 양쪽으로 나눠 정의한다.
>
> **최종 갱신**: 2026-09-18

## 1. collector 계층 (`src/collectors/`)

기존 `docs/coding-standards.md` §4·§5의 규칙을 그대로 승계한다 — 새로 바뀐 것은 없고, 여기서는 API
계층과 대비해서 다시 정리한다.

- **예외를 삼키지 않는다.** `fetch_today()`/`fetch_all()`은 네트워크·파싱 실패 시 예외를 그대로
  던진다. 내부에서 `try/except: pass`로 조용히 넘어가지 않는다.
- **재시도는 `BaseCollector.run()`이 전담한다** (`src/collectors/base.py`). 서브클래스가 직접
  재시도 루프를 짜지 않는다. 기본 3회, 180초 간격이며 모두 실패하면 마지막 예외를 다시 던진다.
  ```python
  # src/collectors/base.py 발췌
  for attempt in range(self.retry_count + 1):
      try:
          items = self.transform(fetch_fn())
          ...
          return items
      except Exception as e:
          last_error = e
          if attempt < self.retry_count:
              time.sleep(self.retry_delay)
  raise last_error
  ```
- **로깅은 표준 `logging` 모듈을 쓰지 않는다.** 팀원 기존 관례를 그대로 따라 `print(f"[{source}]
  message")` 패턴을 쓴다. `BaseCollector.run()`이 수집 건수/저장 경로/재시도 로그를 이미 통일된
  형태로 출력하므로 서브클래스에서 추가로 찍을 필요가 없다.
- **여러 collector를 한 번에 돌릴 때(`scripts/run_collectors.py`)는 한 소스의 실패가 전체를 막지
  않는다** — 소스마다 `try/except`로 감싸고, 실패한 소스 이름만 모아 마지막에 요약 출력한다.
  ```python
  # scripts/run_collectors.py 발췌
  for collector in _build_collectors():
      try:
          items = collector.run(mode="today")
      except Exception as e:
          print(f"[run_collectors] {source} 실패(전체 재시도 소진): {e}")
          failures.append(source)
          continue
      ...
  ```

## 2. API 계층 (`src/api/`)

collector 계층과 원칙은 같지만("예외를 삼키지 않는다") 표현 방식이 다르다 — API는 HTTP 응답으로
결과를 알려야 하므로 예외를 **도메인 예외 → HTTP 예외로 변환**하는 계층이 하나 더 있다.

### 2-1. 도메인 예외 → HTTP 응답 매핑 — `AppError` 계층 + 중앙 핸들러

**(2026-09-18 아키텍처 변경 — 이력은 `logs/error-handling-and-logging.md` 참고)** 이 저장소와 같은
팀/작성자가 관리하는 sibling 프로젝트 `GraphNode`(Node.js/Express)의 중앙 에러 처리 패턴
(`src/app/middlewares/error.ts` + `AppError` 서브클래스 계층)을 이 저장소 규모에 맞게 이식했다 —
라우터마다 반복되던 `try/except DomainError: raise HTTPException(...)` 상용구를 없애고, 도메인
예외 스스로 HTTP 상태코드/에러코드/메시지를 갖게 했다.

**`AppError` 계층 — 단일 진실 공급원: `src/api/errors.py`**

```python
# src/api/errors.py
class AppError(Exception):
    http_status: int = 500
    code: str = "INTERNAL_ERROR"

    def __init__(self, detail: str, *, details: dict | None = None):
        self.detail = detail
        self.details = details
        super().__init__(detail)

class NotFoundError(AppError):        # 404 — 리소스가 없음
    http_status = 404
    code = "NOT_FOUND"

class ValidationError(AppError):      # 400 — 도메인 규칙 위반(형식은 맞지만 값이 부적절)
    http_status = 400
    code = "VALIDATION_FAILED"

class UnprocessableEntityError(AppError):  # 422 — 허용 집합(Enum) 밖이거나 알 수 없는 참조
    http_status = 422
    code = "UNPROCESSABLE_ENTITY"

class ConflictError(AppError):        # 409 — 현재 리소스 상태와 충돌
    http_status = 409
    code = "CONFLICT"
```

`ValidationError`(400)와 `UnprocessableEntityError`(422)를 굳이 나눈 이유: FastAPI가 pydantic
검증 실패에 이미 422를 쓰므로("형식은 맞는데 의미가 잘못됨" 성격의 값 — `InvalidCollectionTypeError`,
`InvalidPolicyStatusError`, `UnknownCrawlSourceError`)은 그 관례를 따라 422로, 그 외 도메인 규칙
위반(`InvalidCursorError`, `InvalidPublishStatusError`)은 400으로 유지했다(이 구분은 이번
리팩터 전부터 라우터가 이미 하던 상태코드 선택을 그대로 승계한 것 — 새로 바뀐 기준이 아니다).

서비스 모듈(`src/api/services/*.py`)의 도메인 예외는 이 구체 서브클래스 중 하나를 상속해 자기
메시지를 스스로 만든다:

```python
# src/api/services/activity_service.py
class ActivityNotFoundError(NotFoundError):
    def __init__(self, activity_id: str):
        self.activity_id = activity_id
        super().__init__(f"activity not found: {activity_id}")

# src/api/routers/activities.py — try/except 없음, 서비스 호출 후 그대로 반환
# (NOT_FOUND_RESPONSE는 src/api/responses/activities.py, to_activity_read는 src/api/presenters/activity_presenter.py)
@router.get("/{activity_id}", response_model=ActivityRead, responses=NOT_FOUND_RESPONSE)
def get_activity(activity_id: str, service: ActivityService = Depends(get_activity_service)) -> ActivityRead:
    doc = service.get_activity(activity_id)
    return to_activity_read(doc)
```

`main.py`가 `AppError` 베이스 클래스 하나에만 핸들러를 등록해두면, Starlette가 예외 타입의 MRO를
따라 가장 구체적으로 일치하는 핸들러를 찾아 서브클래스 각각을 자동으로 처리한다 — 서브클래스를
일일이 등록할 필요가 없다:

```python
# src/api/main.py
app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)
```

**서비스/리포지토리 계층은 여전히 FastAPI를 몰라야 한다**(`fastapi` import 금지,
`layer-responsibilities.md` 참고) — `AppError`는 `fastapi`가 아니라 순수 파이썬 `Exception` 하위
클래스이므로 이 원칙과 충돌하지 않는다. `HTTPException`은 이제 라우터에도 거의 등장하지 않는다
(FastAPI 자체가 던지는 자동 검증 실패 등 프레임워크 내부 경로만 예외).

새 도메인 예외를 추가할 때: 서비스 모듈 안에서 위 4개 구체 서브클래스 중 상황에 맞는 것을 골라
상속한다(404/400/422/409 중 어디에도 안 맞는 새로운 HTTP 상태가 실제로 필요해지면 그때
`src/api/errors.py`에 새 서브클래스를 추가한다 — 지금은 이 저장소가 실제로 쓰는 상태코드만 만든다).
라우터는 서비스를 호출하고 예외를 그대로 전파시키기만 하면 된다.

**계층 경계를 넘는 예외 — `src/core/services/`의 예외는 `AppError`를 상속하지 않는다**:
`src/core/services/`(예: `crawl_runner.py`)는 `scripts/run_collectors.py`가 API 서버 없이 단독
실행하는 공유 모듈이라 `src/api`(따라서
`AppError`)를 몰라야 한다(§ "repository는 전부 src/infra/repositories/에 둔다"와 같은 판단 기준,
`layer-responsibilities.md` 참고). 예: `src/core/services/crawl_runner.py`의 `UnknownSourceError`는
그대로 bare `Exception`으로 남아 있고, `CrawlJobService.create_job()`(API 계층)이 같은 상황을
API 전용 `UnknownCrawlSourceError(UnprocessableEntityError)`로 별도 정의해 쓴다(자세한 근거는
`src/api/services/crawl_job_service.py`의 `UnknownCrawlSourceError` docstring 참고).

**응답 포맷 — RFC 9457 Problem Details**(`Content-Type: application/problem+json`):

```json
{
  "type": "about:blank",
  "title": "Not Found",
  "status": 404,
  "detail": "activity not found: 000000000000000000000000",
  "instance": "/activities/000000000000000000000000",
  "code": "NOT_FOUND",
  "correlationId": "adb7a689-fbf0-431f-85fe-561d379a14b9"
}
```

필드 설계 결정(전부 `src/api/errors.py` 모듈 docstring에도 동일하게 남아 있다 — 코드와 문서가
어긋나지 않게 이 문서를 갱신할 때는 그쪽도 함께 확인한다):

- **`type`**: 이 저장소는 GraphNode(`https://graphnode.dev/problems/<kebab>`)처럼 배포된 공개 문서
  도메인이 없다. 없는 도메인을 지어내는 대신 RFC 9457이 명시한 기본값 `"about:blank"`를 모든
  에러에 그대로 쓴다 — 문제 유형별 문서 페이지가 실제로 생기면 그때 실제 URI로 바꾼다.
- **`title`**: `code`에서 파생한다(`NOT_FOUND` → `"Not Found"`, `_title_from_code()`). 클래스마다
  title을 따로 하드코딩하지 않는다 — code 하나만 정의하면 title은 결정론적으로 계산되어 둘이
  어긋날 일이 없다.
- **`instance`**: `request.url.path`(실제 요청 경로) — GraphNode와 동일한 관례.
- **`code`**: 머신 판별용 SCREAMING_SNAKE_CASE 코드. RFC 9457 표준 필드는 아니지만, RFC가 허용하는
  확장 멤버 방식으로 추가했다(GraphNode도 `code`를 같은 방식으로 추가한다).
- **`correlationId`**: 이 저장소에는 기존에 요청 상관관계 ID가 전혀 없었다(GraphNode는
  `traceparent` 헤더를 읽는 미들웨어가 있지만, 그 정도 분산 트레이싱 인프라는 이번 범위가 아니다).
  최소 구현으로 `src/api/core/correlation.py`의 `CorrelationIdMiddleware`가 요청마다 `uuid4()`를
  생성해 `request.state.correlation_id`에 저장하고, `app_error_handler`/`unhandled_exception_handler`
  둘 다 이 값을 응답 바디와 로그 라인(§2-3) 양쪽에 싣는다. 요청 헤더로 들어온 trace id를
  재사용하는 것 같은 헤더 전파는 하지 않는다(서비스가 하나뿐이라 분산 트레이싱이 필요 없음).
- **`details`**: 선택적 구조화된 추가 컨텍스트(`AppError(detail, details=...)`) — 지금은 실제로
  쓰는 예외가 없어 대부분 응답에서 생략된다(필드 자체는 `schemas/errors.py`의 `ProblemDetail`에
  이미 있다).

`src/api/schemas/errors.py`의 `ProblemDetail` pydantic 모델이 이 모양을 그대로 옮겨, 각 라우터의
`responses={...}`가 openapi.json에 정확한 에러 응답 스키마를 남기게 한다.

**호환성 주의(Breaking Change)**: 이전에는 에러 응답이 `{"detail": "..."}` 하나였다. 이 값은 여전히
`detail` 필드로 남아 있지만, 이제 `type`/`title`/`status`/`instance`/`code`/`correlationId`가 함께
온다 — 옛 형태만 파싱하던 기존 API 소비자가 있다면 영향을 받는다(이력·영향범위는
`logs/error-handling-and-logging.md` 참고). `sdk/`(FE SDK 코드젠)는 이번 작업 범위가 아니다 —
후속 작업에서 이 `openapi.json`을 기준으로 갱신한다.

### 2-1-1. 앱 시작 시 MongoDB가 아직 안 떠 있는 경우

`src/api/main.py`의 `lifespan`이 시작 시 `ensure_indexes()`(인덱스 생성)를 호출하는데, 이때 MongoDB가
아직 기동되지 않았다면 **앱 시작 자체를 실패시키지 않는다** — 예외를 잡아 경고 로그만 남기고
서버는 계속 뜬다:

```python
# src/api/main.py
try:
    ensure_indexes()
except Exception as e:
    logging.getLogger("taco_infocroll.api").warning(
        "MongoDB 인덱스 생성 실패(서버는 계속 기동함, DB 연결 필요한 요청만 실패함): %s", e
    )
```

이렇게 하는 이유: 로컬 데모에서 API 서버와 MongoDB를 따로 띄우는 순서가 매번 정확할 필요가 없게
하기 위함(예: `uvicorn`을 먼저 켜고 `docker compose up mongo`를 나중에 켜도 API 프로세스 자체는
죽지 않는다). DB가 필요 없는 엔드포인트(`/health`, `/docs`)는 이 경우에도 정상 응답하고, DB가 필요한
요청만 §2-2의 500 에러로 개별 실패한다. MongoDB 연결 자체도 `MONGODB_SERVER_SELECTION_TIMEOUT_MS`
(기본 5000ms)로 빠르게 실패하도록 짧게 잡았다 — pymongo 기본값(30초)만큼 요청이 멈춘 것처럼 보이지
않게 하기 위함(`mongodb-schema.md` "인덱스 생성 시점" 절 참고).

### 2-2. 처리되지 않은 예외(500)

`AppError`가 아닌 나머지 모든 예외(진짜 예상 못 한 500)는 `src/api/errors.py`의
`unhandled_exception_handler`가 잡아 스택트레이스를 클라이언트에 노출하지 않고 고정된 `detail`
("internal server error")로 응답한다 — §2-1의 `AppError` 응답과 동일한 RFC 9457 Problem Details
포맷(`type: "about:blank"`, `code: "INTERNAL_ERROR"`, `status: 500`, `correlationId` 포함)이며,
실제 예외 메시지는 클라이언트 응답이 아니라 `logger.exception`(correlationId 포함)으로만 남는다
(정보 노출 방지 원칙 — 이 부분은 이번 리팩터 전과 동일하게 유지했다). `main.py`가 `AppError`용
핸들러와 별개로 등록한다:

```python
# src/api/errors.py
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    correlation_id = _correlation_id(request)
    logger.exception("unhandled error on %s %s: %s (correlationId=%s)",
                      request.method, request.url.path, exc, correlation_id)
    return _problem_response(request=request, status_code=500, code="INTERNAL_ERROR",
                              detail="internal server error", correlation_id=correlation_id)

# src/api/main.py
app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)
```

### 2-2-1. 예외적으로 예외를 삼키는 경우 — `crawl_jobs` 백그라운드 실행

`CrawlJobService.execute_job()`(`src/api/services/crawl_job_service.py`, `/crawl-jobs` 수동 크롤링
트리거 API — `docs/collector-integration.md` §6)은 위 "예외를 삼키지 않는다" 원칙의 의도적 예외다.
`BackgroundTasks`로 실행되는 함수라 예외가 발생해도 HTTP 클라이언트에 전달할 방법이 없으므로(응답은
이미 보내진 뒤다), 여기서는 예외를 잡아 작업 문서(`crawl_jobs` 컬렉션)에 `status="failed"` +
`error`(예외 메시지)로 기록한다 — 예외를 버리는 것이 아니라 "HTTP 응답 대신 저장소에 기록하는"
형태로 전달 경로만 바꾼 것이다. 클라이언트는 `GET /crawl-jobs/{job_id}`로 실패 사유를 조회한다.

```python
# src/api/services/crawl_job_service.py 발췌
try:
    result = run_all(self._db) if target == "all" else run_source(self._db, target)
except Exception as e:  # noqa: BLE001 — 백그라운드 실행 실패를 작업 상태로 남기기 위한 의도적 흡수
    self._repository.mark_failed(job_id, str(e))
    return
self._repository.mark_completed(job_id, result)
```

### 2-3. 로깅 — 표준 `logging` 모듈 + 앱 시작 시 1회 설정

collector와 달리 API 서버는 표준 `logging` 모듈을 쓴다(요청마다 다른 컨텍스트를 다뤄야 하고,
uvicorn 자체가 `logging`을 쓰기 때문에 맞춘다). 설정은 `src/api/core/logging.py` 한 곳에서만
한다 — 다른 모듈이 `logging.basicConfig`를 직접 호출하지 않는다.

```python
# src/api/core/logging.py
LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"

def configure_logging(settings: Settings) -> None:
    level = logging.DEBUG if settings.api_env == "local" else logging.INFO
    logging.basicConfig(level=level, format=LOG_FORMAT)
```

`main.py`의 `lifespan`이 앱 시작 시 `configure_logging(settings)`을 딱 한 번 호출한다. 각 모듈은
`logging.getLogger("taco_infocroll.api.<모듈>")`로 자신의 로거만 얻어 쓴다(예:
`src/api/errors.py`의 `logger = logging.getLogger("taco_infocroll.api")`).

- **로그 레벨 기준**: `api_env=local`이면 `DEBUG`, 그 외(dev/prod)는 `INFO`. `api_env` 값은
  `.env`/Infisical에서 주입한다(`secrets-and-config.md` 참고).
- **무엇을 로그로 남기나**: 처리되지 않은 예외(`logger.exception`, 스택트레이스 포함), 앱
  시작/종료, 컬렉션 인덱스 생성 여부. 정상 요청 하나하나를 access-log 수준으로 남기는 건
  uvicorn 기본 access log에 맡기고 애플리케이션 코드에서 중복으로 찍지 않는다.
- **민감정보를 로그에 남기지 않는다**: API 키, DB URI(자격증명 포함 가능), 요청/응답 바디 전체를
  그대로 로그에 찍지 않는다.

## 3. 요약 표

| 계층 | 예외를 던지는 곳 | 예외를 잡는 곳 | 재시도 | 로깅 도구 |
|---|---|---|---|---|
| collector | `fetch_today`/`fetch_all` | `BaseCollector.run()`(재시도 후 최종 raise) | `run()` 내장(3회/180초) | `print(f"[source] ...")` |
| scripts/run_collectors.py | collector.run() | 소스별 `try/except`(전체 중단 방지) | 없음(개별 collector의 재시도에 위임) | `print` |
| API 서비스/레포지토리 | 도메인 예외(`AppError` 서브클래스 — `ActivityNotFoundError` 등) | `src/api/errors.py`의 `app_error_handler`(`main.py`가 `AppError`에 등록, 라우터는 `try/except` 없음) | 없음(재시도가 필요하면 클라이언트가 재요청) | `logging.warning`(`src/api/core/logging.py`, correlationId 포함) |
| `/crawl-jobs` 백그라운드 실행 | `crawl_runner.run_source()`/`run_all()` | `CrawlJobService.execute_job()`(예외를 삼켜 작업 문서에 failed로 기록 — §2-2-1) | 없음(재시도가 필요하면 클라이언트가 새 작업을 다시 트리거) | 없음(상태는 `crawl_jobs` 컬렉션 조회로 확인) |
| API 전역 | `AppError`가 아닌 나머지 모든 예외(진짜 500) | `src/api/errors.py`의 `unhandled_exception_handler`(`main.py`가 `Exception`에 등록) | 없음 | `logging.exception`(correlationId 포함) |

두 핸들러 모두 §2-1의 RFC 9457 Problem Details 포맷으로 응답한다(`Content-Type:
application/problem+json`) — 상태코드/코드/detail만 다르고 바디 모양은 동일하다.
