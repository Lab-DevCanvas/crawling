# 에러 처리 · 로깅 표준

> 버전: 1.6 · 최종 갱신: 2026-11-02
> 역할/범위: 예외를 어디서 잡고, 어떻게 HTTP 응답과 로그로 바꾸는지에 대한 표준을 collector 계층과
> API 계층 양쪽으로 나눠 정의한다. 예외 클래스가 무엇이 있고 새 예외를 어디에 두는지는
> [`exceptions.md`](./exceptions.md)가 다룬다.

## 1. collector 계층 (`src/collectors/`)

collector 계층의 예외·로깅 규칙은 이 절이 단일 진실이다
([`coding-standards.md`](./coding-standards.md)는 여기로 링크만 한다).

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
- **여러 collector를 한 번에 돌릴 때는 한 소스의 실패가 전체를 막지 않는다** — 소스 단위 실패
  격리는 `src/core/services/collection/crawl_runner.py`의 `run_all()`이 수행한다(collector를 만드는
  것도 실행하는 것도 이 함수이고, `scripts/run_collectors.py`는 그 반환값을 콘솔에 출력하는 얇은
  CLI 래퍼다). `run_all()`은 소스별 예외를 흡수해 `failures[소스] = 예외 메시지` 형태의 dict에
  모으고 다음 소스로 넘어간다. **요청 1건 / 수집 1회 / 소스 하나**라는 세 층의 실패 처리가 각각
  어디에서 일어나는지는 [`collector-integration.md`](./collector-integration.md) §3-1의 표가
  소유한다 — 여기서는 "예외를 버리지 않고 소스 단위로 격리한다"는 원칙만 둔다.

## 2. API 계층 (`src/api/`)

collector 계층과 원칙은 같지만("예외를 삼키지 않는다") 표현 방식이 다르다 — API는 HTTP 응답으로
결과를 알려야 하므로 예외를 **도메인 예외 → HTTP 예외로 변환**하는 계층이 하나 더 있다.

### 2-1. 도메인 예외 → HTTP 응답 매핑 — `AppError` 계층 + 중앙 핸들러

라우터마다 `try/except DomainError: raise HTTPException(...)`을 반복하지 않는다. 도메인 예외가
스스로 HTTP 상태코드(`http_status`)·에러코드(`code`)·메시지(`detail`)를 들고 있고, 앱에 한 번
등록한 중앙 핸들러가 그것을 응답으로 바꾼다.

예외 계층 자체(`AppError`와 상태코드별 서브클래스)와 예외 전체 목록은 `src/shared/errors/`가
소유한다 — [`exceptions.md`](./exceptions.md)를 본다. 여기서는 그 예외가 응답이 되는 경로만 다룬다.

```python
# src/shared/errors/activity.py — 예외는 자기 상태코드·메시지를 스스로 갖는다
class ActivityNotFoundError(NotFoundError):
    def __init__(self, activity_id: str):
        self.activity_id = activity_id
        super().__init__(f"activity not found: {activity_id}")


# src/api/routers/activities.py — try/except 없음, 서비스 호출 후 그대로 반환
# (NOT_FOUND_RESPONSE는 src/api/responses/activities.py, to_activity_read는 src/api/presenters/activity_presenter.py)
@router.get("/{activity_id}", response_model=ActivityRead, responses=NOT_FOUND_RESPONSE)
def get_activity(
    activity_id: str, service: ActivityService = Depends(get_activity_service)
) -> ActivityRead:
    doc = service.get_activity(activity_id)
    return to_activity_read(doc)
```

`main.py`가 `AppError` 베이스 클래스 하나에만 핸들러를 등록해두면, Starlette가 예외 타입의 MRO를
따라 가장 구체적으로 일치하는 핸들러를 찾아 서브클래스 각각을 자동으로 처리한다 — 서브클래스를
일일이 등록할 필요가 없다:

```python
# src/api/main.py
app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)
```

핸들러 세 개는 `src/api/errors/handlers.py`에, 그 핸들러들이 공통으로 쓰는 응답 조립은
`src/api/errors/problem_details.py`에 있다. 이 두 파일이 `fastapi`를 아는 유일한 에러 관련
코드다 — **서비스/리포지토리 계층은 여전히 FastAPI를 몰라야 하고**
([`layer-responsibilities.md`](./layer-responsibilities.md)), 예외 계층이 순수 파이썬이므로 그
원칙과 충돌하지 않는다. `HTTPException`은 라우터에도 등장하지 않는다.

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

필드별 의미와 예시 값은 `src/api/schemas/errors.py`의 `ProblemDetail` 필드 설명이 소유한다 — 그
설명이 그대로 `openapi.json`과 [`api-reference.md`](./api-reference.md)에 실리므로 여기에 다시 적으면
두 벌이 된다. 각 필드를 왜 그렇게 정했는지(`type`을 `about:blank`로 고정한 근거, `title`을 `code`에서
파생시키는 근거, 상관관계 ID를 바디와 헤더 양쪽에 싣는 근거, 요청 검증 실패에 `VALIDATION_FAILED`가
아니라 `REQUEST_VALIDATION_FAILED`를 쓰는 근거)는 `src/api/errors/problem_details.py`와
`src/api/errors/handlers.py`의 docstring이 소유한다.

이 문서가 소유하는 것은 그 값들이 **어디서 생기는가**라는 경로 하나다 — `correlationId`는
`src/api/middleware/correlation.py`의 `CorrelationIdMiddleware`가 요청마다 `uuid4()`를 만들어
`request.state.correlation_id`에 저장하고, 세 핸들러가 `get_correlation_id(request)`로 꺼내 응답
바디·응답 헤더 `X-Correlation-Id`·로그 라인(§2-3)에 함께 싣는다. 요청 헤더로 들어온 trace id를
재사용하는 헤더 전파는 하지 않는다(서비스가 하나뿐이라 분산 트레이싱이 필요 없다).

`src/api/schemas/errors.py`의 `ProblemDetail` pydantic 모델이 이 모양을 그대로 옮겨, 각 라우터의
`responses={...}`가 openapi.json에 정확한 에러 응답 스키마를 남기게 한다.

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

`AppError`가 아닌 나머지 모든 예외(진짜 예상 못 한 500)는 `src/api/errors/handlers.py`의
`unhandled_exception_handler`가 잡아 스택트레이스를 클라이언트에 노출하지 않고 고정된 `detail`
("internal server error")로 응답한다 — §2-1의 `AppError` 응답과 동일한 RFC 9457 Problem Details
포맷(`type: "about:blank"`, `code: "INTERNAL_ERROR"`, `status: 500`, `correlationId` 포함)이며,
실제 예외 메시지는 클라이언트 응답이 아니라 `logger.exception`(correlationId 포함)으로만 남는다
(정보 노출 방지 원칙).

```python
# src/api/errors/handlers.py
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    correlation_id = get_correlation_id(request)
    logger.exception(
        "unhandled error on %s %s: %s (correlationId=%s)",
        request.method,
        request.url.path,
        exc,
        correlation_id,
    )
    return problem_response(
        request=request,
        status_code=500,
        code="INTERNAL_ERROR",
        detail="internal server error",
        correlation_id=correlation_id,
    )
```

### 2-2-1. HTTP 응답이 없는 경로의 예외 전달 — `crawl_jobs` 백그라운드 실행

"예외를 삼키지 않는다"는 "예외를 버리지 않는다"는 뜻이지 "항상 위로 다시 던진다"는 뜻이 아니다.
**예외는 반드시 호출자가 읽을 수 있는 경로 하나로 전달되어야 한다** — 그 경로가 HTTP 응답일 수도,
저장소에 남는 작업 상태일 수도 있다.

`CrawlJobService.execute_job()`(`src/api/services/crawl_job_service.py`, `/crawl-jobs` 수동 크롤링
트리거 API — [`collector-integration.md`](./collector-integration.md) §7)이 후자다. `BackgroundTasks`로
실행되는 함수라 예외가 발생한 시점에는 응답이 이미 나간 뒤여서 HTTP로 알릴 방법이 없다. 그래서
예외를 잡아 작업 문서(`crawl_jobs` 컬렉션)에 `status="failed"` + `error`(예외 메시지)로 기록하고,
클라이언트는 `GET /crawl-jobs/{job_id}`로 실패 사유를 읽는다.

```python
# src/api/services/crawl_job_service.py 발췌
        try:
            if target == ALL_SOURCES_TARGET:
                result = self._runner.run_all()
            else:
                result = self._runner.run_source(target)
        except Exception as e:  # noqa: BLE001 — 백그라운드 실행 실패를 작업 상태로 남기기 위한 의도적 흡수
            self._repository.mark_failed(job_id, str(e))
            return

        self._repository.mark_completed(job_id, result)
```

### 2-3. 로깅 — 표준 `logging` 모듈 + 앱 시작 시 1회 설정

collector와 달리 API 서버는 표준 `logging` 모듈을 쓴다(요청마다 다른 컨텍스트를 다뤄야 하고,
uvicorn 자체가 `logging`을 쓰기 때문에 맞춘다). 설정은 `src/api/logging_setup.py` 한 곳에서만
한다 — 다른 모듈이 `logging.basicConfig`를 직접 호출하지 않는다.

```python
# src/api/logging_setup.py
LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def configure_logging(settings: Settings) -> None:
    level = logging.DEBUG if settings.api_env == "local" else logging.INFO
    logging.basicConfig(level=level, format=LOG_FORMAT)
    logging.getLogger("uvicorn.error").setLevel(level)
```

마지막 줄은 uvicorn이 자기 로거를 따로 들고 있기 때문이다 — `basicConfig`만으로는 uvicorn 쪽
레벨이 바뀌지 않아 애플리케이션 로그와 서버 로그의 상세도가 갈린다.

`main.py`의 `lifespan`이 앱 시작 시 `configure_logging(settings)`을 딱 한 번 호출한다. 각 모듈은
`logging.getLogger("taco_infocroll.api.<모듈>")`로 자신의 로거만 얻어 쓴다(예:
`src/api/errors/handlers.py`의 `logger = logging.getLogger("taco_infocroll.api")`).

- **로그 레벨 기준**: `api_env=local`이면 `DEBUG`, 그 외(dev/prod)는 `INFO`. `api_env` 값은
  `.env`(배포 서버에서는 컨테이너 환경변수)에서 주입한다(`secrets-and-config.md` 참고).
- **무엇을 로그로 남기나**: 처리되지 않은 예외(`logger.exception`, 스택트레이스 포함), 앱
  시작/종료, 컬렉션 인덱스 생성 여부. 정상 요청 하나하나를 access-log 수준으로 남기는 건
  uvicorn 기본 access log에 맡기고 애플리케이션 코드에서 중복으로 찍지 않는다.
- **민감정보를 로그에 남기지 않는다**: API 키, DB URI(자격증명 포함 가능), 요청/응답 바디 전체를
  그대로 로그에 찍지 않는다.

## 3. 요약 표

| 계층 | 예외를 던지는 곳 | 예외를 잡는 곳 | 재시도 | 로깅 도구 |
|---|---|---|---|---|
| collector | `fetch_today`/`fetch_all` | `BaseCollector.run()`(재시도 후 최종 raise) | `run()` 내장(3회/180초) | `print(f"[source] ...")` |
| 전체 소스 일괄 수집 | `collector.run()` | `crawl_runner.run_all()`의 소스별 `try/except`(실패를 `failures` dict에 모으고 다음 소스로 진행 — `collector-integration.md` §3-1) | 없음(개별 collector의 재시도에 위임) | `print`(`scripts/run_collectors.py`가 요약 출력) |
| API 서비스/레포지토리 | 도메인 예외(`AppError` 서브클래스 — `ActivityNotFoundError` 등) | `src/api/errors/handlers.py`의 `app_error_handler`(`main.py`가 `AppError`에 등록, 라우터는 `try/except` 없음) | 없음(재시도가 필요하면 클라이언트가 재요청) | `logging.warning`(`src/api/logging_setup.py`, correlationId 포함) |
| `/crawl-jobs` 백그라운드 실행 | `crawl_runner.run_source()`/`run_all()`(`UnknownSourceError`/`SourceDisabledError` 포함) | `CrawlJobService.execute_job()`(예외를 삼켜 작업 문서에 failed로 기록 — §2-2-1) | 없음(재시도가 필요하면 클라이언트가 새 작업을 다시 트리거) | 없음(상태는 `crawl_jobs` 컬렉션 조회로 확인) |
| API 전역(요청 검증) | FastAPI/pydantic의 `RequestValidationError` | `src/api/errors/handlers.py`의 `validation_error_handler`(`main.py`가 `RequestValidationError`에 등록) | 없음 | `logging.warning`(correlationId 포함) |
| API 전역 | `AppError`가 아닌 나머지 모든 예외(진짜 500) | `src/api/errors/handlers.py`의 `unhandled_exception_handler`(`main.py`가 `Exception`에 등록) | 없음 | `logging.exception`(correlationId 포함) |
| 정제 배치(`scripts/run_refinement.py`) | AI 공급자 어댑터(`RefinementAIError`) | 항목별 호출부(해당 항목만 REVIEW_REQUIRED로 넘기고 배치는 계속) | anthropic SDK의 `max_retries` | `print` |

세 핸들러 모두 §2-1의 RFC 9457 Problem Details 포맷으로 응답한다(`Content-Type:
application/problem+json`) — 상태코드/코드/detail만 다르고 바디 모양은 동일하다. 어떤 예외가 어떤
상태코드로 나가는지는 [`exceptions.md`](./exceptions.md) §2 표에 있다.

## 실행 로그 보관 정책 — 1개월

**실행 로그와 작업 이력은 1개월까지만 둔다.** 수집한 데이터와 버전 이력은 로그가 아니므로 이 정책의
대상이 아니다.

| 대상 | 어디에 남나 | 보관을 지키는 장치 |
|---|---|---|
| 상시 컨테이너(API·오케스트레이터·RAG) | 기계의 journald | `MaxRetentionSec=1month`, 크기 상한 500MB (`scripts/gcp_vm_ready.sh`) |
| 오케스트레이터 작업 로그 파일 | `/opt/airflow/logs` | 하루 한 번 30일 지난 파일 삭제 (`deploy/airflow/run-components.sh`) |
| 오케스트레이터 메타데이터 | SQLite | 하루 한 번 `airflow db clean` (같은 스크립트) |
| 작업 이력·실패 기록 | MongoDB | 30일 TTL 인덱스 |

크기 상한을 먼저 넘으면 1개월이 되기 전에 오래된 것부터 지운다. 디스크를 다 쓰면 다음 배포가 빌드
중에 실패하기 때문에 크기를 기간보다 우선한다.

컨테이너 로그를 journald로 보내는 이유: Docker 기본 방식은 크기로만 회전해 기간을 보장하지 못하고,
컨테이너를 교체하면 로그가 함께 사라진다.

**비밀값을 로그에 남기지 않는다.** 외부 호출의 예외 메시지에는 인증 값이 든 주소가 들어 있으므로, 수집
진입점의 표준 출력·표준 오류를 거르는 지점을 둔다.

## AI 검색 로그

AI 검색은 요청 식별자·처리 결과·소요 시간만 기록하고 사용자 질문과 공고 원문은 기록하지 않는다. API 로깅 설정은 로컬에서도 `pymongo` 로거를 WARNING으로 제한해 드라이버의 쿼리·응답 디버그 로그를 억제한다. 검색 저장소의 실패 로그에는 검색어와 예외 본문 대신 예외 유형만 남긴다.
