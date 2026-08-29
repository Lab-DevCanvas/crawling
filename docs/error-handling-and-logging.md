# 에러 처리 · 로깅 표준

> **이 문서의 역할/범위**: `Project/crawling` 저장소에서 예외를 어디서 잡고, 어떻게 로그를 남기는지에
> 대한 표준을 collector 계층과 API 계층 양쪽으로 나눠 정의한다.
>
> **작성일**: 2026-08-24 · **최종 갱신**: 2026-08-27 · **버전**: 1.2.0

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

### 2-1. 도메인 예외 → HTTP 응답 매핑

서비스 계층은 파이썬 예외(`ActivityNotFoundError` 등)를 던지고, **라우터가 그 예외를
`HTTPException`으로 변환한다.** 서비스/리포지토리 계층은 FastAPI를 몰라야 하므로(`fastapi` import
금지, `layer-responsibilities.md` 참고) HTTPException은 항상 라우터 레벨에서만 등장한다.

```python
# src/api/services/activity_service.py
class ActivityNotFoundError(Exception):
    def __init__(self, activity_id: str):
        self.activity_id = activity_id
        super().__init__(f"activity not found: {activity_id}")

# src/api/routers/activities.py
@router.get("/{activity_id}", response_model=ActivityRead)
def get_activity(activity_id: str, service: ActivityService = Depends(get_activity_service)):
    try:
        doc = service.get_activity(activity_id)
    except ActivityNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="activity not found")
    return _to_read_model(doc)
```

새 도메인 예외를 추가할 때: 서비스 모듈 안에 예외 클래스를 정의 → 그 예외를 발생시키는 서비스 메서드를
호출하는 라우터에서만 `try/except`로 잡아 적절한 HTTP 상태코드로 변환한다. 여러 라우터가 같은 예외를
반복해서 변환한다면(3곳 이상) 그때 `src/api/errors.py`에 공통 핸들러로 승격한다.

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

라우터가 잡지 않은 나머지 모든 예외는 `src/api/errors.py`의 전역 핸들러가 잡아 스택트레이스를
클라이언트에 노출하지 않고 `{"detail": "internal server error"}`(500)로 통일한다. 이 핸들러는
`main.py`에서 등록한다:

```python
# src/api/errors.py
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled error on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(status_code=500, content={"detail": "internal server error"})

# src/api/main.py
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
| API 서비스/레포지토리 | 도메인 예외(`ActivityNotFoundError` 등) | 라우터(`try/except` → `HTTPException`) | 없음(재시도가 필요하면 클라이언트가 재요청) | `logging`(`src/api/core/logging.py`) |
| `/crawl-jobs` 백그라운드 실행 | `crawl_runner.run_source()`/`run_all()` | `CrawlJobService.execute_job()`(예외를 삼켜 작업 문서에 failed로 기록 — §2-2-1) | 없음(재시도가 필요하면 클라이언트가 새 작업을 다시 트리거) | 없음(상태는 `crawl_jobs` 컬렉션 조회로 확인) |
| API 전역 | 처리되지 않은 나머지 예외 | `src/api/errors.py` 전역 핸들러 | 없음 | `logging.exception` |
