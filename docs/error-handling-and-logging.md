# 에러 처리 · 로깅 표준

> 버전: 2.18 · 최종 갱신: 2026-12-30
> 역할/범위: 예외를 어디서 잡고, 어떻게 HTTP 응답과 로그로 바꾸는지에 대한 표준을 collector 계층과
> API 계층 양쪽으로 나눠 정의한다. 예외 클래스가 무엇이 있고 새 예외를 어디에 두는지는
> [`exceptions.md`](./exceptions.md)가 다룬다. **무엇을 어디에 얼마나 남기고 알림에 무엇을
> 싣는지는** [관측·감사 정책](./observability-policy.md)이 소유한다 — 이 문서는 "예외를 어떻게
> 다루는가"까지이고, 그 뒤의 보존·추적·알림 내용은 그쪽이다.

## 1. collector 계층 (`src/collectors/`)

collector 계층의 예외·로깅 규칙은 이 절이 단일 진실이다
([`coding-standards.md`](./coding-standards.md)는 여기로 링크만 한다).

- **예외를 삼키지 않는다.** `fetch_today()`/`fetch_all()`은 네트워크·파싱 실패 시 예외를 그대로
  던진다. 내부에서 `try/except: pass`로 조용히 넘어가지 않는다.
- **항목은 상세까지 받았을 때만 저장한다.** 상세 요청과 파서도 실패를 빈 값으로 바꾸지 않고 예외로
  올린다. 항목 하나의 실패를 다루는 곳은 `DetailTracker`(`src/collectors/outcome.py`) 한 곳이다 — 그
  항목을 이번 회차에서 빼고 사유를 `collection_failures`에 남기며, 기존 문서는 건드리지 않는다. 지난
  회차의 상세를 이어 쓰지 않는다. 맞지 않는 정보가 연결될 수 있기 때문이다.
- **상세에는 두 종류가 있고, 어느 쪽인지 수집기가 선언한다**(`detail_completes_item`). 위 규칙은
  **항목을 완성하는** 상세(목록에 없는 필수 값이 상세에만 있다)에 대한 것이다. 상세가 값을
  **덧붙이기만** 하는 소스는 상세를 못 받아도 항목을 남긴다 — 그러지 않으면 **값 하나를 더
  얻으려는 시도가 실패했다는 이유로 이미 가진 항목을 버린다.** 사람인 채용이 그 경우다(달력은 그
  날짜에만 그 공고를 싣기 때문에, 한 회차에서 뺀 공고는 다음 날 어디에도 없다).

  두 종류 **모두 실패를 기록한다.** 덧붙이는 상세의 실패도 회차 상태에 반영된다 — 조용히 비는
  것과 못 받은 것을 가를 수 없으면, 뒤늦게 채우는 회차가 무엇을 대상으로 삼아야 할지 모른다.
- **실패는 종류에 따라 다르게 다룬다.** 분류는 `collector_http.get_detail()`이 소유한다.

  | 종류 | 무엇 | 동작 |
  |---|---|---|
  | 일시(`TRANSIENT`) | 네트워크·타임아웃·5xx | 총 3회, 지수 백오프로 재시도. 그래도 안 되면 그 항목만 제외 |
  | 영구(`PERMANENT`) | 구조 변경·파싱 실패, 404/410 | 재시도 없이 그 항목만 제외 |
  | 설정(`SourceConfigError`) | 그 밖의 4xx(인증·권한) | 소스를 즉시 끝내고 재시도하지 않는다 |
  | 한도(`QuotaExhaustedError`) | `Retry-After` 없는 429, 남은 한도 0 | 호출을 멈추고 남은 항목은 다음 회차로 미룬다(실패 아님) |

  `Retry-After`가 있는 429는 그만큼(상한 `collector_retry_after_max_seconds`) 기다렸다 다시 보낸다.
- **수집 전체 재시도는 `BaseCollector.run()`이 맡는다** (`src/collectors/base.py`). 기본 3회, 180초
  간격이며 모두 실패하면 마지막 예외를 다시 던진다. 다시 해도 같은 실패(`SourceConfigError`, 401/403)는
  재시도하지 않는다. 항목별 실패와 한도 소진은 예외가 아니라 결과(`self.outcome`)로 남으므로 재시도를
  부르지 않고, 호출 한도를 다시 쓰는 일도 없다.
- **회차 상태**는 `SUCCESS`(대상 전부, 대상 0건 포함)·`PARTIAL`(대상 일부 실패)·`FAILED`(대상 전부
  실패 또는 저장 실패)다. 기준은 이번 회차의 대상이고, 한도로 미룬 항목은 "이연"으로 따로 센다.
  `scripts/run_collectors.py`는 `FAILED`일 때만 1로 끝난다.
- **비밀값은 나가는 길목에서 지운다.** HTTP 예외의 기본 문구에는 키가 든 URL이 그대로 있다. 예외를
  글로 바꾸는 곳은 `collector_http.describe_error()`를 쓰고, 저장되는 사유와 작업 이력은
  `src/shared/secret_scrub.py`의 `scrub()`을 지나며, 수집 진입점은 표준 출력·오류 자체를 감싸 예외 추적까지
  덮는다.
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
요청만 §2-2의 500 에러로 개별 실패한다. API 경로의 MongoDB 연결은 `MONGODB_SERVER_SELECTION_TIMEOUT_MS`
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
    _report(
        request, exc, correlation_id
    )  # 추적에 남기고 알린다. 응답은 기다리지 않는다(`delivery.py`)
    return problem_response(
        request=request,
        status_code=500,
        code="INTERNAL_ERROR",
        detail="internal server error",
        correlation_id=correlation_id,
    )
```

오류가 사건과 알림이 되기까지:

```mermaid
flowchart TD
  E[API에서 예외가 났다] --> K{어떤 예외인가}
  K -->|4xx로 답하는 AppError| N[응답과 로그만]
  K -->|저장소 연결 끊김| D[503으로 답하고<br/>하루 요약이 센다]
  K -->|그 밖의 5xx| T["track_error()"]
  ST[검색 스트림의 오류] --> T
  T --> S[(Sentry 사건)]
  BA[배치에서 회차를 멈춘 예외] --> AU["audited_round"]
  AU --> S
  AU -->|사건 주소를 로그에 적는다| NO
  OT[작업 실패·기계 감시·배포 검증·발행 실패] --> NO["notify()"]
  NO -->|사건 주소가 이미 있으면 그대로, 없으면 만든다| S
  S -->|주소| DC[Discord 알림]
```

**5xx로 답한 오류는 전부 Sentry에 한 번 남고, 그 주소를 단 알림이 한 통 간다.** 이름을 붙인
`AppError`라도 5xx면 우리 쪽의 고장이라 똑같이 다룬다. 남기는 함수는 `src/api/errors/handlers.py`의
`track_error()` 하나이고, 두 핸들러와 검색 스트림(`src/api/streams/ai_search.py`)이 지난다. 스트림은
응답이 이미 시작돼 핸들러를 지나지 않으므로 `report_stream_error()`로 들어온다. SDK의 자동 수집은 전부
껐다 — 켜면 같은 오류가 로그를 통해 한 번 더 남는다. 4xx와 저장소 커넥션 끊김은 남기지 않는다.

| 무엇 | 어떻게 |
|---|---|
| 알림과 연결 | 알림에 `Sentry: <주소>` 줄을 더한다. 사건의 `trace_id` 태그가 알림·로그·응답의 요청 식별자와 같다 |
| 보내는 것 | 예외의 종류와 메시지, 터진 위치와 주변 소스, 경로 틀, 메서드, 상태, 오류 코드와 세부(`details`), 기계 이름, 환경 이름, 배포된 커밋(`release`), 방문자의 무작위 식별자 |
| 지나온 길 | 오류 전에 그 요청이 한 일을 시각·걸린 시간과 함께 싣는다(breadcrumbs): 우리 로그, 저장소 명령과 모음 이름, 바깥 모델 호출. 모으는 곳은 `src/shared/observability/trail.py`이고 저장소의 조건·문서는 담지 않는다 |
| 보내지 않는 것 | 요청 본문·쿠키·헤더·질의 문자열·지역 변수. 보낼 항목만 옮기므로 SDK가 새 항목을 더해도 나가지 않는다 |
| 메시지를 가리는 규칙 | 서버의 비밀값, 전화번호·주민등록번호·카드번호·메일 주소의 모양, 그리고 검증 오류와 저장소 오류가 메시지에 붙이는 입력값 자리를 지운다. 규칙이 모르는 형태의 글은 남을 수 있다 |
| 그 사람의 행동 | 방문자를 아는 요청이면 알림과 사건에 PostHog의 사람 화면과 화면 녹화 주소를 단다(`POSTHOG_PROJECT_ID`가 있을 때) |
| 배치 | 감사 경계(`scripts/audit_trail.py`의 `audited_round`)를 지난 예외를 남기고 그 주소를 로그에 적는다 |
| 나머지 실패 알림 | 오케스트레이터의 작업, 기계 감시, 배포 검증, 발행 회차의 실패는 알림을 보내는 길목(`scripts/orchestration/notifications.py`의 `notify()`)이 사건을 만들어 주소를 단다(`scripts/orchestration/error_events.py`). 보고에 배치가 남긴 주소가 이미 있으면 새로 만들지 않고 그 주소를 쓴다 |

전송 실패는 로그에 남기고 응답과 알림에 영향을 주지 않는다. 켜는 방법은
[제품 분석](./product-analytics.md) 9절이 소유한다.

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

### 2-3. 로깅 — 표준 `logging` 모듈 + 프로세스 시작 시 1회 설정

collector와 달리 API 서버는 표준 `logging` 모듈을 쓴다(요청마다 다른 컨텍스트를 다뤄야 하고,
uvicorn 자체가 `logging`을 쓰기 때문에 맞춘다). 설정은
`src/shared/observability/logging_setup.py` 한 곳에서만 한다 — 다른 모듈이
`logging.basicConfig`를 직접 호출하지 않는다.

```python
# src/shared/observability/logging_setup.py
LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"


def configure_logging(settings: Settings) -> None:
    level = logging.DEBUG if settings.api_env == "local" else logging.INFO
    logging.basicConfig(level=level, format=LOG_FORMAT)
    logging.getLogger("uvicorn.error").setLevel(level)
```

마지막 줄은 uvicorn이 자기 로거를 따로 들고 있기 때문이다 — `basicConfig`만으로는 uvicorn 쪽
레벨이 바뀌지 않아 애플리케이션 로그와 서버 로그의 상세도가 갈린다.

**그 자리가 `src/api/` 밖에 있는 이유**: 같은 모양을 쓰는 프로세스가 API 서버만이 아니다.
배치 컨테이너(수집·색인·검색 동기화·하루 요약)도 같은 모양으로 적어야 알림이 들고 온 추적
식별자로 그 기계의 줄을 거를 수 있다. 고르는 자리가 `src/api/` 안에 있던 동안 배치 진입점은
그것을 부를 수 없었고, 그 줄들에는 식별자도 없고 JSON도 아니었다.

부르는 자리는 **각 프로세스의 진입점**이다 — 두 앱의 `lifespan`(`src/api/main.py`,
`src/api/workbench.py`)과 각 배치 스크립트의 `main()`이 딱 한 번 부른다. 각 모듈은
`logging.getLogger("taco_infocroll.<계층>.<모듈>")`로 자신의 로거만 얻어 쓴다(예:
`src/api/errors/handlers.py`의 `logger = logging.getLogger("taco_infocroll.api")`).

- **로그 레벨 기준**: `api_env=local`이면 `DEBUG`, 그 외(dev/prod)는 `INFO`. `api_env` 값은
  `.env`(배포 서버에서는 컨테이너 환경변수)에서 주입한다(`secrets-and-config.md` 참고).
- **무엇을 로그로 남기나**: 처리되지 않은 예외(`logger.exception`, 스택트레이스 포함), 앱
  시작/종료, 컬렉션 인덱스 생성 여부. 정상 요청 하나하나를 access-log 수준으로 남기는 건
  uvicorn 기본 access log에 맡기고 애플리케이션 코드에서 중복으로 찍지 않는다.
- **민감정보를 로그에 남기지 않는다**: API 키, DB URI(자격증명 포함 가능), 요청/응답 바디 전체를
  그대로 로그에 찍지 않는다.

- **배치의 저장 실패는 세 단계로 다룬다.** 먼저 드라이버: 서버 선택은
  `MONGODB_BATCH_SERVER_SELECTION_TIMEOUT_MS`(기본 30초)만큼 기다리고, `retryWrites`가 서버를 고른 뒤의
  네트워크 오류를 한 번 다시 보낸다. 그다음 앱: `src/infra/retry.py`의 `StorageRetry`가 연결 계열 오류만
  총 3회, 지수 백오프로 다시 시도하고 횟수를 결과(`storage_retries`)에 남긴다. 수집은 다시 돌리지 않는다.
  마지막으로 실패 처리: 그 소스를 `FAILED`로 끝내고 다음 소스는 계속 돈다.

## 3. 요약 표

| 계층 | 예외를 던지는 곳 | 예외를 잡는 곳 | 재시도 | 로깅 도구 |
|---|---|---|---|---|
| collector | `fetch_today`/`fetch_all` | `BaseCollector.run()`(재시도 후 최종 raise) | `run()` 내장(3회/180초) | `print(f"[source] ...")` |
| 전체 소스 일괄 수집 | `collector.run()` | `crawl_runner.run_all()`의 소스별 `try/except`(실패를 `failures` dict에 모으고 다음 소스로 진행 — `collector-integration.md` §3-1) | 없음(개별 collector의 재시도에 위임) | `print`(`scripts/run_collectors.py`가 요약 출력) |
| API 서비스/레포지토리 | 도메인 예외(`AppError` 서브클래스 — `ActivityNotFoundError` 등) | `src/api/errors/handlers.py`의 `app_error_handler`(`main.py`가 `AppError`에 등록, 라우터는 `try/except` 없음) | 없음(재시도가 필요하면 클라이언트가 재요청) | `logging.warning`(`src/shared/observability/logging_setup.py`가 세운 모양, correlationId 포함) |
| `/crawl-jobs` 백그라운드 실행 | `crawl_runner.run_source()`/`run_all()`(`UnknownSourceError`/`SourceDisabledError` 포함) | `CrawlJobService.execute_job()`(예외를 삼켜 작업 문서에 failed로 기록 — §2-2-1) | 없음(재시도가 필요하면 클라이언트가 새 작업을 다시 트리거) | 없음(상태는 `crawl_jobs` 컬렉션 조회로 확인) |
| API 전역(요청 검증) | FastAPI/pydantic의 `RequestValidationError` | `src/api/errors/handlers.py`의 `validation_error_handler`(`main.py`가 `RequestValidationError`에 등록) | 없음 | `logging.warning`(correlationId 포함) |
| API 전역 | `AppError`가 아닌 나머지 모든 예외(진짜 500) | `src/api/errors/handlers.py`의 `unhandled_exception_handler`(`main.py`가 `Exception`에 등록) | 없음 | `logging.exception`(correlationId 포함) |
| 정제 배치(`scripts/run_refinement.py`) | AI 공급자 어댑터(`RefinementAIError`) | 항목별 호출부(해당 항목만 REVIEW_REQUIRED로 넘기고 배치는 계속) | anthropic SDK의 `max_retries` | `print` |

세 핸들러 모두 §2-1의 RFC 9457 Problem Details 포맷으로 응답한다(`Content-Type:
application/problem+json`) — 상태코드/코드/detail만 다르고 바디 모양은 동일하다. 어떤 예외가 어떤
상태코드로 나가는지는 [`exceptions.md`](./exceptions.md) §2 표에 있다.

## 오케스트레이터 작업의 재시도 — **기본은 재시도하지 않는다**

이 저장소의 오케스트레이터 작업은 **거의 전부 재시도가 0이다.** 그것은 빠뜨린 것이 아니라 고른
정책이고, 이 절이 그 정책을 소유한다.

**왜 0인가.** 재시도의 소유권을 저장소에 둔 자리가 있다 — 색인은 공고마다 시도 횟수를 작업 상태
테이블에 세고, 한도를 넘기면 '포기'로 적는다. 여기에 Airflow 재시도를 겹치면 **같은 실패가 두 번
세어져** 공고가 설계보다 빨리 포기 상태로 가고, 포기 상태를 읽는 곳은 아직 없어서 그 공고는 영구히
미색인으로 남는다. 그동안 화면은 초록이다. 그래서 "재시도를 더하면 안전해진다"가 이 저장소에서는
거짓이다.

**무엇이 재시도되는가.** 소스 목록을 읽는 작업(`collect_sources.sources`), 하루 요약을
보내는 작업(`daily_digest.send`), 되돌아온 고장을 보내는 작업(`daily_digest.recurring`). 셋 다
**바깥에 한 번 말을 거는 일**이고, 실패가 일시적인 쪽이 더 흔하며, 다시 해도 비용이 거의 들지
않는다(되돌아온 고장을 세는 일은 그 기계의 파일을 한 번 읽는 것뿐이다). 포스터 보충과 교차 판독 작업(`collect_sources.retry_ocr`, `collect_sources.verify_ocr`)도 실행 실패 시 한 번 더 시작한다. 이미 시도한 공고는 저장된 대기 시간을 지킨다. 일반 수집·색인·판정·마케팅 회차는 다시 돌리면 **같은
비용(공급자 호출·크롤링)을 다시 쓰고**, 그 실패는 대개 일시적이지 않다.

**종료 코드 137(메모리 상한)과 124(시간 초과)는 재시도하지 않는다.** 재시도해도 같은 상한, 같은
시간, 같은 자리에서 다시 죽는다 — 손 쓸 곳은 상한이거나 수집 방식이다. 둘을 구별해 기록하는 것은
`scripts/orchestration/containers.py`가, 걸리기 직전의 실행 위치를 남기는 것은
`scripts/limit_watch.py`가 소유한다.

**HTTP 클라이언트의 요청 로그는 경고부터 남긴다**(`logging_setup.py`). 그 INFO 줄에는 요청 주소 전체가
들어가고, 공공 API는 인증키를 주소에 싣는다.

**재시도가 있으면 간격을 적는다.** 적지 않으면 Airflow 기본값에 기대게 되고, 그 기본값은 판을
올릴 때 조용히 바뀐다.

**컨테이너를 띄우는 작업에는 작업 상한을 둔다.** 회차 상한만 있으면 매달린 작업이 워커 자리를 쥔
채 회차 상한까지 가고, 그 뒤에서 밀린 회차의 이유는 아무 곳에도 남지 않는다.

### 지금 값 — 이 표를 이 문서가 소유한다

`scripts/check_retry_policy.py`가 `dags/`를 읽어 이 표와 대조한다. 값을 바꾸는 사람은 **이 표를
같이 고치지 않으면 통과하지 못한다.** 표에 없는 자리가 하나 있다 — `reindex_all.reindex`는
`@task`가 아니라 원격 작업 연산자이고, 상한과 재시도를 그 연산자가 인자로 들고 있다.

| DAG | 작업 | 재시도 | 간격 | 작업 상한 |
|---|---|---|---|---|
| `auto_repair` | `wake` | 0 | 없음 | CONFIG.timeout |
| `auto_repair` | `repair` | 0 | 없음 | CONFIG.timeout |
| `auto_repair` | `settle` | 0 | 없음 | CONFIG.timeout |
| `build_golden_set` | `build` | 0 | 없음 | CONFIG.timeout |
| `build_golden_set` | `verify` | 0 | 없음 | 없음 |
| `collect_sources` | `sources` | 1 | 10분 | 없음 |
| `collect_sources` | `collect` | 0 | 10분 | CONFIG.source_timeout |
| `collect_sources` | `record` | 0 | 10분 | 없음 |
| `collect_sources` | `verify` | 0 | 10분 | 없음 |
| `collect_sources` | `verify_quality` | 0 | 10분 | 없음 |
| `collect_sources` | `retry_ocr` | 1 | 10분 | CONFIG.source_timeout |
| `collect_sources` | `verify_ocr` | 1 | 10분 | CONFIG.source_timeout |
| `daily_digest` | `send` | 1 | 5분 | CONFIG.source_timeout |
| `daily_digest` | `recurring` | 1 | 5분 | 없음 |
| `daily_digest` | `marketing_silence` | 1 | 5분 | CONFIG.source_timeout |
| `evaluate_pipelines` | `pipelines` | 0 | 없음 | CONFIG.timeout |
| `evaluate_pipelines` | `evaluate` | 0 | 없음 | CONFIG.timeout |
| `evaluate_pipelines` | `summarize` | 0 | 없음 | 없음 |
| `evaluate_rag_suite` | `golden` | 0 | 없음 | GOLDEN.timeout |
| `evaluate_rag_suite` | `evidence` | 0 | 없음 | EVIDENCE.timeout |
| `evaluate_rag_suite` | `judge` | 0 | 없음 | JUDGE.timeout |
| `evaluate_rag_suite` | `summarize` | 0 | 없음 | 없음 |
| `evaluate_variants` | `compare` | 0 | 없음 | CONFIG.timeout |
| `evaluate_variants` | `verify` | 0 | 없음 | 없음 |
| `gather_rag_evidence` | `gather` | 0 | 없음 | CONFIG.timeout |
| `gather_rag_evidence` | `verify` | 0 | 없음 | 없음 |
| `index_changes` | `index` | CONFIG.task_retries | 없음 | CONFIG.timeout |
| `index_changes` | `verify` | 0 | 없음 | 없음 |
| `index_changes` | `refresh_cache` | CACHE_REFRESH_RETRIES | 1분 | COLLECTION.source_timeout |
| `publish_marketing` | `wake` | 0 | 없음 | TRIGGER_TIMEOUT |
| `publish_marketing` | `confirm` | 0 | 없음 | CONFIRM_POKE_TIMEOUT |
| `refine_activities` | `check_ready` | 0 | 없음 | CONFIG.timeout |
| `refine_activities` | `refine` | 0 | 없음 | CONFIG.timeout |
| `reindex_all` | `choices` | 0 | 없음 | 없음 |

### 멈춤·크래시에서 돌아오는 경로

| 무엇이 죽었나 | 무엇이 되살리나 | 재시도되나 |
|---|---|---|
| 작업 안의 컨테이너(상한·시간 초과·오류) | 되살리지 않는다 — 그 회차의 그 자리만 실패로 남는다 | 위 표대로(대개 아니오) |
| 작업 프로세스가 매달림 | 작업 상한 → 그래도 안 되면 회차 상한(`dagrun_timeout`) | 위 표대로 |
| Airflow 구성요소 하나(스케줄러·DAG 파서·API) | `deploy/airflow/run-components.sh`가 **나머지도 끝내고** 컨테이너를 재시작 정책에 맡긴다 — 반쪽 상태("화면은 초록인데 회차가 안 돈다")를 만들지 않는다 | 해당 없음 |
| 컨테이너 자체 | Docker `--restart unless-stopped`(`scripts/gcp_deploy_airflow.sh`). `always`가 아닌 이유: 사람이 **의도적으로 멈춘** 컨테이너를 되살리지 않아야 한다 | 해당 없음 |
| 컨테이너는 살아 있는데 응답이 없음 | 그 기계의 `taco-orchestrator-watch.timer`(1분마다, `scripts/watch_orchestrator_machine.py`). 연달아 실패할 때만 다시 띄우고 알린다. 횟수와 예외는 [Airflow 운영](./airflow-operations.md) "멈추거나 죽었을 때"가 소유한다 | 해당 없음 |
| 기계 재부팅 | `systemctl enable --now docker`(`deploy/vm-startup/install-docker.sh`) → 위 정책이 컨테이너를 다시 띄운다 | 해당 없음 |
| 오케스트레이터가 통째로 멈춤 | 기계 **밖에서** 보는 상시 검증(`.github/workflows/server-verify.yml`, 하루 한 번)이 원장 신선도로 알아채고 이슈를 연다 | 해당 없음 |

감시자를 감시 대상 안에 두지 않는다 — 그래서 멈춘 컨테이너는 컨테이너 밖에서, 기계 전체의 멈춤은 기계
밖(GitHub Actions)에서 본다.

## 알림을 받았을 때 — **어디부터 볼지 기계가 먼저 말한다**

**모든 알림 끝에 "찾아갈 자리"가 붙는다** — Airflow 화면, n8n 화면, 저장소. 붙이는 자리는 보내는
길목 하나(`scripts/orchestration/notifications.py`의 `notify`)이고, 뿌리 주소는 보낼 곳
(`WebhookTarget.bases`)이 들고 온다. 그래서 새 알림을 더해도 링크를 따로 달 필요가 없다. 값은
`AIRFLOW_BASE_URL`·`N8N_BASE_URL`·`REPO_BASE_URL`이고 각 환경이 자기 "한 곳"에서 읽어 넘긴다 —
오케스트레이터는 `dags/_config.py`, 컨테이너는 `Settings`, 기계 감시는 그 기계의 환경 파일, n8n은 자기
컨테이너 환경(`scripts/setup_n8n.sh`). 본문에 이미 그 시스템의 주소가 있으면(회차 보고의 회차 화면,
작업이 죽었을 때의 Airflow 회차 주소) 다시 적지 않는다. 값이 비면 지우지 않고 **비어 있다고** 적는다 —
설정이 빠진 것을 알아채게 하려는 것이다. 지금 두 주소는 기계의 임시 외부 IP다. 기계를 껐다 켜면
바뀌므로 그때 Infisical 값을 고친다.

알림에는 역추적 전문이 첨부로 붙는다. 그 글을 그대로 넘기면 손댈 자리와 돌려 볼 시험이 나온다.

```
python scripts/triage_incident.py --traceback <첨부 파일>
```

나오는 것 넷이다 — **손댈 파일**(터진 자리부터, 이 저장소의 것만), **검색어**(역추적에 나온 함수
이름과 예외 종류), **번진 범위**(그 파일을 쓰는 파일들), **돌릴 시험**(그 범위를 덮는 `tests/`의
파일들). 그대로 붙여 돌릴 pytest 한 줄도 함께 낸다.

모델을 부르지 않는다. 역추적은 그 자체가 **정확한 파일 경로와 함수 이름**을 들고 있어서, 무엇을
찾을지 모델에 물으면 이미 아는 것을 다시 지어내게 하는 일이 된다. 번지는 범위도 import 관계로
정적으로 나온다. 그래서 이 도구는 0원이고, 사람이 쓰든 자동 수정 루프가 쓰든 같은 답을 준다
(`docs/self-healing-plan.md`의 2단계).

### 수정안까지 받아 보려면 — 그림자 모드

```
python scripts/propose_incident_fix.py --traceback <첨부 파일>
```

같은 역추적으로 **수정안(diff)**까지 만들어 파일로 남긴다. 그리고 그 수정안이 건드려도 되는 것만
건드렸는지 판정한다 — 시험의 기존 줄, 검사 관문, 스키마, 배포 설정, 그리고 이 루프 자신은
건드릴 수 없다(`scripts/selfheal/guard.py`가 코드로 막는다).

**적용하지 않는다.** 고치지도, 머지하지도, 배포하지도 않는다. 종료 코드로 셋을 가른다 —
`0` 받을 수 있는 안을 만들었다, `3` 안을 만들지 않았다(키가 없거나 모델이 못 고친다고 했다),
`4` 만들었지만 경계를 넘어 버렸다.

이 단계는 **키가 들어오면 켜진다**(`SELFHEAL_MODEL_API_KEY`). 키가 없으면 "꺼져 있다"를 말하고
종료 코드 3으로 끝난다 — 조용히 성공하지 않는다. 분석(위 `triage_incident.py`)은 모델을 쓰지
않으므로 키 없이도 그대로 돈다.

**이 선발을 믿고 전체 회귀를 건너뛰지 않는다.** 문자열로 불러오는 자리는 import로 보이지 않아
선발이 놓칠 수 있다. 고른 시험으로 반복하고, 통과한 뒤 전체를 한 번 돌리는 순서가 설계다 —
번지는 끝까지 보지 못한 경우에는 그 사실을 출력이 말한다.

## 알림의 등급 — **손쓸 일인가**가 가른다

처리되지 않은 예외는 전부 500과 `FAILURE`로 갔다. 그 결과 **손쓸 일이 없는 고장이 손쓰라고**
불렀다. 2026-12-10 오후에 온 알림이 그것이다:

```
종류: OperationalError ← ProtocolViolation
메시지: FATAL 08P01: database removed
```

`database removed`는 우리 DB가 한 말이 아니다. 사이에 있는 **연결 풀러**가 하는 말이다 —
pgbouncer는 설정을 다시 읽거나 자동 생성된 데이터베이스가 만료될 때 클라이언트를 끊으면서
`FATAL`과 SQLSTATE `08P01`을 보낸다. DB는 살아 있었다. 그런데 사람은 그 문장을 "DB가
사라졌다"로 읽었다.

지금은 이렇게 갈린다:

| 고장 | 응답 | 알림 등급 | 왜 |
|---|---|---|---|
| 커넥션이 죽었다(연결 계층 SQLSTATE 또는 풀이 죽음으로 표시) | 503 + `Retry-After` | `WARNING`, **하루 요약으로 묶어서** | 다시 하면 된다. 500은 "다시 해도 소용없다"로 읽혀서 부르는 쪽이 포기한다 |
| 나머지 처리되지 않은 예외 | 500 | `FAILURE` | 우리 코드가 틀렸다 — 사람이 고쳐야 한다 |

**조용히 삼키지 않는다.** 커넥션이 죽은 것도 알림은 간다 — 다만 **올 때마다가 아니라 하루에
한 번** 센 것이 간다(운영자 결정, 2026-12-10). 등급이 낮아도 올 때마다 오면 채널은 똑같이
시끄럽고, 풀러가 설정을 다시 읽는 순간에는 여러 요청이 동시에 끊겨 한 사건이 알림 여러 개가
된다. 낮춘 것은 등급과 빈도이지 존재가 아니다.

묶는 자리는 `src/shared/errors/digest.py`다. **아는 한계 하나**: 셈을 API 프로세스 안에
들고 있으므로 프로세스가 다시 뜨면 그날 모은 셈이 사라진다. 사고 이력이 사는 파일은 다른
기계에 있어 이 기계가 쓸 수 없고, 새 저장소를 들이는 것은 예산과 단순함 양쪽에 어긋난다.
사건 자체는 구조화 로그에 `storage connection lost`와 요청 식별자로 남으므로 없어지지
않는다 — 요약을 놓친 날은 로그에서 센다.

조용한 날은 아무 말도 하지 않는다. 날짜만 바뀌었다고 "어제 0번"을 보내면 그 알림이 매일
울리는 알림이 되고, 매일 울리는 알림은 한 달 안에 아무도 읽지 않는다.

어느 SQLSTATE가 여기 드는지는 `src/shared/errors/storage.py`가 소유한다. 그 파일이
드라이버나 ORM을 import하지 않는 이유도 거기 적혀 있다 — 이 판단이 필요한 곳(`src/api/errors/`)이
`src.infra`를 볼 수 없기 때문이다.

### 메시지 줄에는 **설명을 적지 않는다**

앞에 붙는 `FATAL 08P01`은 해석이 아니라 **서버가 보낸 필드 그대로**다(psycopg `diag`의 등급과
`sqlstate`). "풀러가 끊었다, DB는 살아 있다" 같은 문장을 넣지 않는 것은 운영자의 판단이다 —
틀릴 수 있는 설명은 원문보다 더 헷갈리게 하고, 사람이 읽기에 모순으로 보인다. 코드 하나로
연결 계층의 고장임이 드러나는 것으로 충분하다.

### 원인은 설정으로 막는다

등급을 내리는 것은 **증상**을 다루는 것이다. 원인은 `src/infra/postgres/engine.py`에 있었다:
`pool_recycle`이 없어 커넥션을 영원히 붙잡았고, 풀러가 먼저 끊은 커넥션이 우리 풀에 살아 있는
것처럼 남았다. `pool_pre_ping`은 꺼낼 때만 보므로 꺼낸 뒤에 끊기면 막지 못한다. 재활용 간격을
풀러의 가장 짧은 기준보다 아래로 두어 그 창을 좁혔다.

## 실행 로그 보관 정책 — 기계 로그는 14일, 나머지는 1개월

**기계의 실행 로그는 14일, 작업 이력은 1개월까지만 둔다.** 수집한 데이터와 버전 이력은 로그가 아니므로 이 정책의
대상이 아니다.

| 대상 | 어디에 남나 | 보관을 지키는 장치 |
|---|---|---|
| 상시 컨테이너(API·오케스트레이터·RAG) | 기계의 journald | `MaxRetentionSec=14day`, 크기 상한 200MB, `ForwardToSyslog=no` (`scripts/gcp_vm_ready.sh`) |
| 오케스트레이터 작업 로그 파일 | `/opt/airflow/logs` | 하루 한 번 30일 지난 파일 삭제 (`deploy/airflow/run-components.sh`) |
| 오케스트레이터 메타데이터 | SQLite | 하루 한 번 `airflow db clean` (같은 스크립트) |
| 작업 이력·실패 기록 | MongoDB | 30일 TTL 인덱스 |
| 바깥에 올린 글의 이력 | MongoDB `marketing_posts` | **지우지 않는다**(운영자 결정) — 이 기록이 중복 발행을 막는 유일한 근거다. 사람이 읽고 잊는 기록이 아니라 기계가 판단에 쓰는 기록이어서 위 줄들과 일부러 다르다([MongoDB 스키마](mongodb-schema.md)) |
| n8n 실행 기록 | 그 기계의 n8n 볼륨(SQLite) | `EXECUTIONS_DATA_PRUNE=true` + `EXECUTIONS_DATA_MAX_AGE=720`(30일) (`scripts/setup_n8n.sh`). 같은 스크립트가 실행 상한도 심는다 — n8n 기본값은 **무제한**이다 |
| cron으로 되돌렸을 때의 수집 로그 | 사용자 홈의 로그 파일 | 하루 한 번 30일 지난 파일 삭제 (`scripts/gcp_deploy.sh`) |
| **배치 컨테이너**(수집·정제·평가·색인·발행) | 기계의 journald, 꼬리표 `taco-<이미지>` | 상시 컨테이너와 같은 장치가 지킨다. `--rm`이 컨테이너와 함께 로그까지 지우므로, 띄우는 자리 하나가 `--log-driver journald`를 늘 붙인다(`scripts/orchestration/containers.py`의 `build_command`) |

크기 상한을 먼저 넘으면 기간이 되기 전에 오래된 것부터 지운다. 디스크를 다 쓰면 다음 배포가 빌드
중에 실패하기 때문에 크기를 기간보다 우선한다.

**왜 1개월에서 14일로 줄였나.** 2026-12-12 오케스트레이터 기계가 84%였다. 상한은 journal에만
걸려 있었는데 journald가 **받은 줄을 syslog로도 넘기고 있어서**, `/var/log/syslog`와
`/var/log/user.log`가 그 상한 **밖에서** 따로 310MB까지 자랐다 — 같은 내용 두 벌 중 둘째에는
아무 상한도 없었다. 넘기기를 끊어 둘째를 없애고(사람이 로그를 읽는 길은 전부 `journalctl`이다),
남은 한 벌의 상한을 200MB·14일로 내렸다. 10GB 기계에서 이미지 하나가 3GB를 넘으므로 로그에
500MB를 내주면 평시 여유가 1GB대로 남는다 — 그 폭에서는 배포 한 번이 디스크를 채운다.

컨테이너 로그를 journald로 보내는 이유: Docker 기본 방식은 크기로만 회전해 기간을 보장하지 못하고,
컨테이너를 교체하면 로그가 함께 사라진다.

**비밀값을 로그에 남기지 않는다.** 외부 호출의 예외 메시지에는 인증 값이 든 주소가 들어 있으므로, 수집
진입점의 표준 출력·표준 오류를 거르는 지점을 둔다.

## AI 검색 로그

AI 검색은 요청 식별자·처리 결과·소요 시간만 기록하고 사용자 질문과 공고 원문은 기록하지 않는다. API 로깅 설정은 로컬에서도 `pymongo` 로거를 WARNING으로 제한해 드라이버의 쿼리·응답 디버그 로그를 억제한다. 검색 저장소의 실패 로그에는 검색어와 예외 본문 대신 예외 유형만 남긴다.
