# `docs/error-handling-and-logging.md` 변경 이력

> 대응 문서: [`../docs/error-handling-and-logging.md`](../docs/error-handling-and-logging.md). 이
> 파일은 로그다 — 현재 API 계약은 대응 문서를 본다.

## 2026-09-18 — `AppError` 계층 + 중앙 예외 핸들러 도입(RFC 9457 Problem Details), 라우터의 `try/except → HTTPException` 상용구 제거

**의도적인 아키텍처 변경이다 — 버그 수정이 아니다.** 같은 팀/작성자가 관리하는 sibling 프로젝트
`GraphNode`(Node.js/Express, `src/app/middlewares/error.ts` + `AppError` 서브클래스 계층,
`CLAUDE.md` "에러 처리" 절)의 중앙 에러 처리 패턴을 이 저장소(FastAPI) 규모에 맞게 이식한 것이다 —
Sentry/Discord 알림, `traceparent` 헤더 전파 같은 GraphNode 고유 인프라는 가져오지 않았다.

**변경 전**: 서비스가 bare `Exception` 서브클래스(`ActivityNotFoundError` 등)를 던지고, 각 라우터
함수가 `try/except DomainError: raise HTTPException(status_code=..., detail=...)`을 반복했다. 에러
응답은 `{"detail": "..."}` 하나였다.

**변경 후**:
- `src/api/errors.py`에 `AppError`(공통 베이스) + `NotFoundError`(404)/`ValidationError`(400)/
  `UnprocessableEntityError`(422)/`ConflictError`(409) 4개 구체 서브클래스를 신설했다. 기존
  도메인 예외 전부(`ActivityNotFoundError`/`ActivityNotMergedError`/`InvalidPublishStatusError`/
  `InvalidCursorError`/`RawItemNotFoundError`/`CrawlJobNotFoundError`/
  `CrawlJobAlreadyRunningError`/`SourceConfigNotFoundError`/`InvalidCollectionTypeError`/
  `InvalidPolicyStatusError`/`PolicyNotApprovedError`)를 이 중 하나를 상속하도록 옮겼다 — 클래스
  이름과 서비스 쪽 호출부(`raise XxxError(...)`)는 그대로 두고, 부모 클래스와 그 클래스가 들고
  있는 데이터(http_status/code/detail)만 바꿨다.
- 예외: `src/common/crawl_runner.py`의 `UnknownSourceError`는 `AppError`를 상속하지 않는다 —
  `src/common/`은 `scripts/run_collectors.py`가 API 서버 없이 단독 실행하는 공유 모듈이라
  `src/api`를 몰라야 하기 때문이다(`docs/layer-responsibilities.md`). 대신
  `CrawlJobService.create_job()`(API 계층)이 같은 상황에서 API 전용 `UnknownCrawlSourceError
  (UnprocessableEntityError)`를 새로 정의해 던진다 — 이 부분만 클래스 이름이 실제로 바뀌었다
  (`tests/unit/test_crawl_job_service.py`의 `test_create_job_rejects_unknown_source`도 함께 갱신).
- 6개 라우터(`activities.py`/`raw.py`/`crawl_jobs.py`/`source_configs.py`) 전체에서
  `try/except DomainError: raise HTTPException(...)` 블록을 제거했다 — 라우터는 서비스를 호출하고
  `AppError` 서브클래스를 그대로 전파시킨다. 안 쓰게 된 `HTTPException` import도 함께 제거했다.
- `main.py`에 `app.add_exception_handler(AppError, app_error_handler)`를 (기존 `Exception` 핸들러와
  별개로) 등록했다. Starlette가 예외 타입의 MRO를 따라가므로 서브클래스를 일일이 등록할 필요가
  없다.
- 응답 포맷을 RFC 9457 "Problem Details for HTTP APIs"로 통일했다
  (`Content-Type: application/problem+json`): `{type, title, status, detail, instance, code,
  correlationId}`. `type`은 이 저장소에 공개 문서 도메인이 없어 RFC 기본값 `"about:blank"`를 쓰고,
  `correlationId`는 신설한 `src/api/core/correlation.py`의 `CorrelationIdMiddleware`가 요청마다
  `uuid4()`를 생성해 채운다(이 저장소 최초의 요청 상관관계 ID 메커니즘 — 헤더 전파 등 분산
  트레이싱 인프라는 만들지 않았다, 서비스가 하나뿐이라 필요 없음).
- 처리되지 않은 500(`unhandled_exception_handler`)도 같은 Problem Details 포맷으로 응답하도록
  바꿨다 — `detail`은 여전히 "internal server error" 고정(정보 노출 방지 원칙 유지), 실제 예외는
  `logger.exception`(correlationId 포함)에만 남는다.
- `src/api/schemas/errors.py`의 `ErrorDetail` 모델을 위 Problem Details 모양으로 다시 정의했다
  (클래스 이름은 유지 — 각 라우터의 `responses={...}`가 이 이름으로 참조 중이라 이름을 바꾸면
  변경 범위가 불필요하게 커진다). `openapi.json`/`docs/api-reference.md`를 재생성했다.
- `CrawlJobService.execute_job()`의 백그라운드 실행 예외 흡수(§2-2-1)는 이번 변경과 무관하게
  그대로 남겨뒀다 — 백그라운드 태스크는 애초에 HTTP 응답을 만들 수 없어 AppError 전파 대상이
  아니다.

**호환성(Breaking Change) — 이 API를 소비하는 쪽에 영향**: 이전에는 모든 에러 응답이
`{"detail": "..."}` 하나였다. `detail` 필드 자체는 그대로 남아 있어 이것만 읽던 소비자는 영향이
없지만, `Content-Type`이 `application/json`에서 `application/problem+json`으로 바뀌었고 바디에
`type`/`title`/`status`/`instance`/`code`/`correlationId`가 새로 추가됐다 — `Content-Type`을 엄격히
검사하거나 바디를 정확히 `{"detail": ...}` 모양으로만 파싱하던 클라이언트는 깨질 수 있다.
`sdk/`(FE SDK 코드젠)는 이번 작업 범위에서 제외했다 — 갱신된 `openapi.json`을 기준으로 후속
작업에서 별도로 처리한다.

**검증**: `pytest -q`(리팩터 전 397 passed 기준, 이번 변경 후에도 397 passed — 기존 테스트는
"detail" in res.json()나 status_code만 확인해서 대부분 그대로 통과했고, `create_job()`의 예외
클래스 변경 하나만 테스트 갱신이 필요했다)/`mypy src/`(리팩터 전 95 files, 이번에
`src/api/core/correlation.py`가 추가돼 96 files — 둘 다 clean).


## 2026-09-18 — 경로 표기 갱신 (src/common/{dto,repositories,refinement,generated} 재배치)

`src/common/dto/`·`repositories/`·`refinement/`·`generated/`를 GraphNode(sibling 프로젝트) 팀
컨벤션에 맞춰 `src/core/{types/persistence,services,ports}/`·`src/infra/repositories/`·
`src/shared/generated/`로 재배치하는 대규모 아키텍처 리팩터(상세 이력은 `logs/migration.md` 같은
날짜 절, 설계 근거는 신규 `docs/architecture.md` 참고)의 일환으로 이 문서의 경로 참조를 전부
갱신했다 — 여기서 서술하는 동작 자체는 바뀌지 않았다(순수 경로 이동).
