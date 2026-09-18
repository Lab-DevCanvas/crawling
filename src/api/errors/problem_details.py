"""
RFC 9457 Problem Details 응답 조립 — 모든 에러 응답이 같은 바디 모양과 `Content-Type`을 갖게 하는
단일 지점.

역할/범위: "무엇이 잘못됐는지"(예외)와 "어떻게 알릴지"(핸들러)는 각각 `src/shared/errors/`와
`handlers.py`가 정한다. 이 파일은 그 결과를 응답 객체로 바꾸는 일만 한다.

응답 예:

    {"type": "about:blank", "title": "Not Found", "status": 404,
     "detail": "activity not found: ...", "instance": "/activities/abc123",
     "code": "NOT_FOUND", "correlationId": "<uuid4>"}

각 필드가 왜 이 값인지(`type`을 `about:blank`로 고정하는 근거, `title`을 `code`에서 파생시키는 근거,
상관관계 ID를 바디와 응답 헤더 양쪽에 싣는 근거)는 이 파일의 상수·함수 docstring이 정본이다.
필드별 의미 서술은 `src/api/schemas/errors.py`의 `ProblemDetail`이, 이 값들이 요청마다 어디서
생겨나는지는 `docs/error-handling-and-logging.md` §2-1이 갖는다.
"""

from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

PROBLEM_CONTENT_TYPE = "application/problem+json"

# RFC 9457 §4.2 — 문제 유형별로 참고할 수 있는 공개 문서가 없으면 "about:blank"를 쓰는 것이
# 스펙이 명시한 기본값이다(존재하지 않는 문서 도메인을 지어내지 않는다).
PROBLEM_TYPE_BLANK = "about:blank"


def _title_from_code(code: str) -> str:
    """`NOT_FOUND` → `"Not Found"`처럼 code에서 사람이 읽는 title을 파생시킨다 — 클래스마다 title을
    따로 하드코딩하면 code와 title이 따로 놀 수 있어, code 하나만 정의하고 title은 거기서
    결정론적으로 계산한다."""
    return code.replace("_", " ").title()


def problem_response(
    *,
    request: Request,
    status_code: int,
    code: str,
    detail: str,
    correlation_id: str,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    """Problem Details 바디와 `X-Correlation-Id` 헤더를 갖춘 응답을 만든다.

    상관관계 ID는 바디의 `correlationId`와 응답 헤더 양쪽에 싣는다 — 인프라/모니터링 도구가 JSON
    바디를 파싱하지 않고도(예: 리버스 프록시 접근 로그, `curl -I`) 헤더만으로 읽을 수 있게 하기
    위함이다."""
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
    response = JSONResponse(
        status_code=status_code, content=content, media_type=PROBLEM_CONTENT_TYPE
    )
    response.headers["X-Correlation-Id"] = correlation_id
    return response
