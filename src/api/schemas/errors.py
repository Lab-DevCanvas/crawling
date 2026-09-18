"""
공통 에러 응답 스키마 — 라우터의 `responses=`가 openapi.json에 이름 있는 스키마로 잡히게 한다.

역할/범위: 이 API가 실제로 내려주는 에러 응답 바디는 RFC 9457 "Problem Details for HTTP APIs"
포맷이다(`Content-Type: application/problem+json`) — `src/api/errors.py`의 `AppError` 계층과
중앙 예외 핸들러(`app_error_handler`/`unhandled_exception_handler`)가 모든 에러 응답을 이 모양으로
통일해서 만든다. 이 파일은 그 모양을 pydantic 모델(`ProblemDetail`)로 한 번 정의해, 각 라우터의
`responses={...}`가 openapi.json에서 참조할 수 있게 한다(라우터 함수 시그니처만 보고는 200 외의
상태코드/바디 모양을 알 수 없음 — FE SDK 코드젠이 참고할 정보가 없다는 뜻).

`type`/`title`/`instance`/`code`/`correlationId` 필드 설계 근거는 `src/api/errors.py` 모듈
docstring을 본다(이 파일은 스키마 모양만 고정하고, 왜 이런 모양인지는 그쪽이 정본).

**이름 변경(2026-09-18 폴리시 패스)**: 이 클래스는 원래 `ErrorDetail`이라는 이름이었다 — 처음
`AppError`/Problem Details 리팩터 당시에는 "이름을 바꾸면 변경 범위가 불필요하게 커진다"는 이유로
유지했지만, 이 모델이 이제 `{detail: str}` 하나가 아니라 RFC 9457 Problem Details 객체 전체를
나타내므로 `ErrorDetail`이라는 이름은 더 이상 실제 모양을 정확히 설명하지 못한다(리뷰 지적사항) —
`ProblemDetail`로 이름을 바꿨다(`logs/error-handling-and-logging.md` 참고).
"""

from typing import Any

from pydantic import BaseModel, Field


class ProblemDetail(BaseModel):
    """`AppError` 서브클래스가 던지는 4xx와 처리되지 않은 500이 내려주는 RFC 9457 Problem Details
    바디 모양. FastAPI 자체 요청 검증 실패(pydantic `RequestValidationError`, 예: POST/PUT 바디
    타입 불일치)도 `validation_error_handler`(`src/api/errors.py`)가 같은 모양으로 변환해 내려준다
    (2026-09-18 이전에는 FastAPI 기본 422 응답을 그대로 내려줘 이 계층을 우회했었다 — 지금은
    해소됐다, `logs/error-handling-and-logging.md` 참고)."""

    type: str = Field(
        default="about:blank",
        description="문제 유형 URI. 이 프로젝트는 배포된 공개 문서 도메인이 없어 RFC 9457 기본값"
        " 'about:blank'를 모든 에러에 그대로 쓴다.",
    )
    title: str = Field(..., description="code에서 파생된 사람이 읽는 제목. 예: 'NOT_FOUND' -> 'Not Found'")
    status: int = Field(..., description="HTTP 상태 코드(응답 상태 코드와 동일)")
    detail: str = Field(..., description="사람이 읽는 에러 메시지")
    instance: str = Field(..., description="에러가 발생한 요청 경로(request.url.path)")
    code: str = Field(..., description="머신 판별용 에러 코드(SCREAMING_SNAKE_CASE). 예: 'NOT_FOUND', 'CONFLICT'")
    correlationId: str = Field(
        ..., description="요청별 상관관계 ID(uuid4) — 서버 로그와 대조해 원인을 추적할 때 쓴다."
    )
    details: dict[str, Any] | None = Field(
        default=None, description="추가 구조화된 컨텍스트(선택 — 대부분의 에러는 비어 있다)"
    )
