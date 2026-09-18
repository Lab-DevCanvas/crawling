"""
공통 에러 응답 스키마 — 라우터의 `responses=`가 openapi.json에 이름 있는 스키마로 잡히게 한다.

역할/범위: 이 API가 실제로 내려주는 에러 응답 바디는 RFC 9457 "Problem Details for HTTP APIs"
포맷이다(`Content-Type: application/problem+json`) — `src/shared/errors/`의 `AppError` 계층과
중앙 예외 핸들러(`src/api/errors/handlers.py`)가 모든 에러 응답을 이 모양으로 통일해서 만든다.
이 파일은 그 모양을 pydantic 모델(`ProblemDetail`)로 한 번 정의해, 각 라우터의
`responses={...}`가 openapi.json에서 참조할 수 있게 한다(라우터 함수 시그니처만 보고는 200 외의
상태코드/바디 모양을 알 수 없음 — FE SDK 코드젠이 참고할 정보가 없다는 뜻).

각 필드의 의미는 아래 `Field(description=...)`이 정본이다 — 그대로 `openapi.json`과 FE SDK 문서에
실린다. 그 값을 왜 그렇게 정했는지는 `src/api/errors/problem_details.py`의 docstring이,
요청마다 어디서 생겨나는지는 `docs/error-handling-and-logging.md` §2-1이 갖는다.
"""

from typing import Any

from pydantic import BaseModel, Field


class ProblemDetail(BaseModel):
    """`AppError` 서브클래스가 던지는 4xx와 처리되지 않은 500이 내려주는 RFC 9457 Problem Details
    바디 모양. FastAPI 자체 요청 검증 실패(pydantic `RequestValidationError`, 예: POST/PUT 바디
    타입 불일치)도 `validation_error_handler`(`src/api/errors/handlers.py`)가 같은 모양으로 변환해
    내려준다."""

    type: str = Field(
        default="about:blank",
        description="문제 유형 URI. 이 프로젝트는 배포된 공개 문서 도메인이 없어 RFC 9457 기본값"
        " 'about:blank'를 모든 에러에 그대로 쓴다.",
    )
    title: str = Field(
        ..., description="code에서 파생된 사람이 읽는 제목. 예: 'NOT_FOUND' -> 'Not Found'"
    )
    status: int = Field(..., description="HTTP 상태 코드(응답 상태 코드와 동일)")
    detail: str = Field(..., description="사람이 읽는 에러 메시지")
    instance: str = Field(..., description="에러가 발생한 요청 경로(request.url.path)")
    code: str = Field(
        ..., description="머신 판별용 에러 코드(SCREAMING_SNAKE_CASE). 예: 'NOT_FOUND', 'CONFLICT'"
    )
    correlationId: str = Field(
        ..., description="요청별 상관관계 ID(uuid4) — 서버 로그와 대조해 원인을 추적할 때 쓴다."
    )
    details: dict[str, Any] | None = Field(
        default=None, description="추가 구조화된 컨텍스트(선택 — 대부분의 에러는 비어 있다)"
    )
