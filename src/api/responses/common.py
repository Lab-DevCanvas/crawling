"""
라우터 `responses=`에 넘기는 OpenAPI 에러 응답 문서화 dict의 공통 타입과 빌더.

역할/범위: 에러 응답 바디는 항상 `ProblemDetail`(`src/api/schemas/errors.py`) 모양이므로, 도메인별
응답 문서화 모듈(`src/api/responses/<router>.py`)은 상태코드와 설명 문자열만 정하면 된다. 이 모듈은
그 반복 구조(`{status: {"model": ProblemDetail, "description": ...}}`)를 한 곳에서 만든다. 실제 에러
응답 변환은 여기서 하지 않는다 — `AppError` 계층(`src/shared/errors/`)과 중앙 예외 핸들러(`src/api/errors/handlers.py`)가 담당하고,
이 모듈은 openapi.json에 남는 응답 계약 메타데이터만 만든다.

여러 dict를 한 엔드포인트에 붙일 때는 `{**A, **B}`로 합친다(같은 상태코드가 겹치면 뒤쪽이 이긴다).
"""

from typing import Any

from src.api.schemas.errors import ProblemDetail

# 타입 별칭을 명시하는 이유: 애너테이션이 없으면 mypy가 dict[int, dict[str, object]]로 추론해
# APIRouter.get/post/... 의 responses= 파라미터 타입(dict[int | str, dict[str, Any]])과 안 맞는다.
ResponsesDoc = dict[int | str, dict[str, Any]]


def problem_response(status_code: int, description: str) -> ResponsesDoc:
    """상태코드 하나에 대해 `ProblemDetail` 바디를 내려준다고 문서화하는 `responses=` 조각을 만든다."""
    return {status_code: {"model": ProblemDetail, "description": description}}
