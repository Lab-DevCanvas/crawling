"""
AppError 계층 + 중앙 예외 핸들러 — 모든 API 에러 응답을 RFC 9457 Problem Details로 통일한다.

역할/범위: 이 파일이 도메인 예외 계층의 유일한 공통 베이스(`AppError`)와, `main.py`에 등록하는
핸들러 함수(`app_error_handler`/`unhandled_exception_handler`) 둘 다를 담당한다.

설계(GraphNode `src/app/middlewares/error.ts`의 중앙 에러 핸들러 패턴을 이 저장소 규모에 맞게 이식—
Sentry/Discord 알림 등 이 프로젝트에 없는 인프라는 가져오지 않았다):

- `AppError`는 `http_status`(int)·`code`(SCREAMING_SNAKE_CASE 머신 코드)·`detail`(사람이 읽는 메시지)·
  선택적 `details`(구조화된 추가 컨텍스트)를 들고 있는 예외 베이스 클래스다. 각 서비스 모듈
  (`src/api/services/*.py`)의 도메인 예외(`ActivityNotFoundError` 등)는 이 파일의 구체 서브클래스
  (`NotFoundError`/`ValidationError`/`UnprocessableEntityError`/`ConflictError`) 중 하나를 상속해
  자신의 HTTP 상태코드·코드·메시지를 스스로 갖는다 — 라우터가 `try/except`로 일일이 변환하지 않는다.
- 라우터는 서비스를 호출하고 `AppError` 서브클래스를 그대로 전파시키면 된다. `main.py`가
  `app.add_exception_handler(AppError, app_error_handler)`로 이 파일의 핸들러를 등록해두면
  Starlette가 예외 타입의 MRO를 따라 가장 구체적으로 일치하는 핸들러를 찾아준다(서브클래스를
  일일이 등록할 필요 없음).
- `unhandled_exception_handler`는 `AppError`가 아닌, 라우터/서비스가 대비하지 못한 나머지 모든
  예외(진짜 500)를 잡는다 — 여전히 `main.py`에서 `Exception`에 대해 별도로 등록한다(§ 기존 동작
  유지, 정보 노출 원칙도 유지: `detail`은 항상 "internal server error" 고정, 실제 예외 메시지는
  로그에만 남긴다).

응답 포맷 — RFC 9457 Problem Details(`Content-Type: application/problem+json`):
    {"type": "about:blank", "title": "Not Found", "status": 404,
     "detail": "activity not found: ...", "instance": "/activities/abc123",
     "code": "NOT_FOUND", "correlationId": "<uuid4>"}

`correlationId`는 바디뿐 아니라 `X-Correlation-Id` 응답 헤더로도 실린다(2026-09-18 리뷰 지적사항
반영) — 인프라/모니터링 도구가 JSON 바디를 파싱하지 않고도 헤더만으로 상관관계 ID를 읽을 수 있게
하기 위함이다. `_problem_response()` 한 곳에서만 헤더를 세팅하므로 `app_error_handler`/
`unhandled_exception_handler`/`validation_error_handler` 모두 자동으로 적용받는다.

설계 결정 근거:
- `type`: 이 저장소는 GraphNode(`https://graphnode.dev/problems/<kebab>`)처럼 배포된 공개 문서
  도메인이 없다. 없는 도메인을 지어내는 대신 RFC 9457이 명시한 기본값 `"about:blank"`를 모든
  타입에 그대로 쓴다(문제 유형별 문서 페이지가 생기면 그때 실제 URI로 바꾼다).
- `title`: `code`에서 파생한 사람이 읽는 제목(`NOT_FOUND` → `"Not Found"`) — 클래스마다 고정
  타이틀을 따로 관리하지 않고 코드 하나로 title/응답을 모두 결정해 어긋날 일이 없게 했다.
- `instance`: `request.url.path`(실제 요청 경로) — GraphNode와 동일한 관례.
- `correlationId`: 이 저장소에는 기존에 요청 상관관계 ID가 전혀 없었다(GraphNode는 `traceparent`
  헤더를 읽는 미들웨어가 있지만, 그 정도 트레이싱 인프라는 이번 범위가 아니다). 최소 구현으로
  `src/api/core/correlation.py`의 미들웨어가 요청마다 `uuid4()`를 생성해 `request.state.correlation_id`에
  저장하고, 이 핸들러들이 그 값을 응답 바디와 로그 라인 양쪽에 싣는다.
"""

import logging
from typing import Any

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger("taco_infocroll.api")

PROBLEM_CONTENT_TYPE = "application/problem+json"

# RFC 9457 §4.2 — 문제 유형별로 참고할 수 있는 공개 문서가 없으면 "about:blank"를 쓰는 것이
# 스펙이 명시한 기본값이다(가짜 도메인을 지어내지 않는다).
PROBLEM_TYPE_BLANK = "about:blank"


class AppError(Exception):
    """모든 API 도메인 예외의 공통 베이스. 서비스 계층은 이 클래스를 직접 쓰지 않고, 아래
    구체 서브클래스(NotFoundError 등)를 상속한 자신만의 도메인 예외를 정의한다."""

    http_status: int = 500
    code: str = "INTERNAL_ERROR"

    def __init__(self, detail: str, *, details: dict[str, Any] | None = None):
        self.detail = detail
        self.details = details
        super().__init__(detail)


class NotFoundError(AppError):
    """리소스가 존재하지 않을 때(404). 예: `ActivityNotFoundError`, `RawItemNotFoundError`."""

    http_status = 404
    code = "NOT_FOUND"


class ValidationError(AppError):
    """요청 파라미터/바디 값 자체는 파싱됐지만 도메인 규칙상 유효하지 않을 때(400). 예:
    `InvalidCursorError`, `InvalidPublishStatusError`."""

    http_status = 400
    code = "VALIDATION_FAILED"


class UnprocessableEntityError(AppError):
    """값이 정해진 허용 집합(Enum 성격) 밖이거나 알 수 없는 참조일 때(422) — 이 저장소는 FastAPI가
    pydantic 검증 실패에 이미 422를 쓰므로, 그와 결이 같은 "형식은 맞지만 의미가 잘못됨" 도메인
    예외도 기존 관례를 따라 400이 아닌 422로 맞춘다. 예: `InvalidCollectionTypeError`,
    `InvalidPolicyStatusError`, `UnknownCrawlSourceError`."""

    http_status = 422
    code = "UNPROCESSABLE_ENTITY"


class ConflictError(AppError):
    """요청 자체는 유효하지만 현재 리소스 상태와 충돌할 때(409). 예: `ActivityNotMergedError`,
    `CrawlJobAlreadyRunningError`, `PolicyNotApprovedError`."""

    http_status = 409
    code = "CONFLICT"


def _title_from_code(code: str) -> str:
    """`NOT_FOUND` → `"Not Found"`처럼 code에서 사람이 읽는 title을 파생시킨다 — 클래스마다
    title을 따로 하드코딩하면 code와 title이 따로 놀 위험이 있어, 하나(code)만 정의하고 title은
    거기서 결정론적으로 계산한다."""
    return code.replace("_", " ").title()


def _problem_response(
    *,
    request: Request,
    status_code: int,
    code: str,
    detail: str,
    correlation_id: str,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    content: dict[str, Any] = {
        "type": PROBLEM_TYPE_BLANK,
        "title": _title_from_code(code),
        "status": status_code,
        "detail": detail,
        "instance": request.url.path,
        "code": code,
        "correlationId": correlation_id,
    }
    if details is not None:
        content["details"] = details
    response = JSONResponse(status_code=status_code, content=content, media_type=PROBLEM_CONTENT_TYPE)
    # 바디의 correlationId와 별개로 헤더에도 싣는다 — 인프라/모니터링 도구가 JSON 바디를 파싱하지
    # 않고도(예: 로드밸런서/리버스프록시 접근 로그, curl -I) 헤더만으로 상관관계 ID를 읽을 수 있게
    # 하기 위함(리뷰 지적사항).
    response.headers["X-Correlation-Id"] = correlation_id
    return response


def _correlation_id(request: Request) -> str:
    """`src/api/core/correlation.py`의 미들웨어가 요청 시작 시점에 채워둔 값을 읽는다. 미들웨어가
    어떤 이유로 실행되지 않은 경로(예: 미들웨어 등록 전 테스트가 요청 객체를 직접 조작)라면
    "unknown"으로 방어한다."""
    return getattr(request.state, "correlation_id", "unknown")


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    """`AppError`(와 그 모든 서브클래스)를 Problem Details 응답으로 변환한다. `main.py`가
    `app.add_exception_handler(AppError, app_error_handler)`로 등록하면, 라우터에서 발생한 도메인
    예외는 별도 `try/except` 없이 여기 한 곳으로 모인다."""
    correlation_id = _correlation_id(request)
    logger.warning(
        "app error on %s %s: [%s] %s (correlationId=%s)",
        request.method,
        request.url.path,
        exc.code,
        exc.detail,
        correlation_id,
    )
    return _problem_response(
        request=request,
        status_code=exc.http_status,
        code=exc.code,
        detail=exc.detail,
        correlation_id=correlation_id,
        details=exc.details,
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """`AppError`가 아닌 나머지 모든 예외(진짜 500) — 스택트레이스를 클라이언트에 노출하지 않고
    고정 메시지("internal server error")로 응답한다(정보 노출 방지 원칙, 기존 동작과 동일). 실제
    예외는 `logger.exception`으로 correlationId와 함께 로그에만 남긴다."""
    correlation_id = _correlation_id(request)
    logger.exception(
        "unhandled error on %s %s: %s (correlationId=%s)",
        request.method,
        request.url.path,
        exc,
        correlation_id,
    )
    return _problem_response(
        request=request,
        status_code=500,
        code="INTERNAL_ERROR",
        detail="internal server error",
        correlation_id=correlation_id,
    )


async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI 자체 요청 검증 실패(pydantic `RequestValidationError` — 예: POST/PUT 바디 타입 불일치,
    쿼리 파라미터 타입 불일치)를 Problem Details로 변환한다.

    **이전 갭(2026-09-18 리팩터 당시 알려진 한계, 이번에 해소)**: `AppError` 계층은 도메인 예외만
    다루므로, FastAPI가 라우터 함수를 호출하기 *전에* pydantic 검증에서 막히는 이 경로는 그 계층을
    거치지 않고 FastAPI 기본 422 응답(`{"detail": [{"loc": ..., "msg": ..., "type": ...}, ...]}`,
    `Content-Type: application/json`)을 그대로 내려줬다 — 이 API의 나머지 모든 에러 경로와 바디
    모양·Content-Type이 달라 일관성이 없었다(`schemas/errors.py`의 `ProblemDetail` 독스트링이 그
    갭을 명시하고 있었다). `main.py`가 `app.add_exception_handler(RequestValidationError,
    validation_error_handler)`로 이 핸들러를 등록하면 Starlette가 `AppError`용 핸들러보다 이쪽을
    먼저 매칭한다(`RequestValidationError`는 `AppError`를 상속하지 않는 별개의 예외 타입).

    FastAPI가 만든 구조화된 에러 목록(각 항목의 `loc`/`msg`/`type`)은 버리지 않고 `details.errors`로
    옮겨 담는다 — SDK/클라이언트가 필드별 원인을 여전히 볼 수 있게 하기 위함(요구사항: "구조화된
    에러 목록을 details 확장 필드로"). `code`는 기존 도메인 400 `ValidationError`가 이미 쓰는
    `"VALIDATION_FAILED"`를 재사용하지 않고 `"REQUEST_VALIDATION_FAILED"`라는 별도 코드를 쓴다 —
    같은 `code` 값이 400과 422 두 상태코드에서 나오면 머신 소비자가 `code`만 보고 상태코드를
    추측할 수 없게 되기 때문이다(둘을 구분해야 하는 이유)."""
    correlation_id = _correlation_id(request)
    errors = jsonable_encoder(exc.errors())
    summary = (
        "; ".join(
            f"{'.'.join(str(part) for part in e.get('loc', ()))}: {e.get('msg', '')}" for e in errors
        )
        or "request validation failed"
    )
    logger.warning(
        "request validation error on %s %s: %s (correlationId=%s)",
        request.method,
        request.url.path,
        summary,
        correlation_id,
    )
    return _problem_response(
        request=request,
        status_code=422,
        code="REQUEST_VALIDATION_FAILED",
        detail=f"request validation failed: {summary}",
        correlation_id=correlation_id,
        details={"errors": errors},
    )
