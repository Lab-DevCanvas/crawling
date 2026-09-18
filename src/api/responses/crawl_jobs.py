"""
`/crawl-jobs` 라우터(`src/api/routers/crawl_jobs.py`)의 에러 응답 문서화 상수.

역할/범위: 각 엔드포인트 데코레이터의 `responses=`에 넘기는 dict만 정의한다 — openapi.json과 FE
SDK 코드젠이 200 외 상태코드의 바디 모양(`ProblemDetail`)과 발생 조건을 알 수 있게 하는 응답 계약
메타데이터다. 실제로 이 상태코드를 만드는 곳은 `CrawlJobService`가 던지는 도메인 예외
(`src/api/services/crawl_job_service.py`)와 중앙 예외 핸들러(`src/api/errors/handlers.py`)다 —
예외 조건이 바뀌면 여기 설명 문자열도 함께 고친다.
"""

from fastapi import status

from src.api.responses.common import ResponsesDoc, problem_response

# 이 422는 두 가지 다른 원인으로 발생할 수 있지만, 둘 다 같은 ProblemDetail 바디 모양이다:
#   (1) payload.source가 등록된 collector source가 아님 -> UnknownSourceError(AppError 서브클래스,
#       app_error_handler가 변환)
#   (2) payload 자체가 CrawlJobCreate 스키마와 안 맞음(예: source가 문자열이 아님) -> FastAPI가
#       던지는 RequestValidationError, validation_error_handler(src/api/errors/handlers.py)가 변환
UNPROCESSABLE_SOURCE_RESPONSE: ResponsesDoc = problem_response(
    status.HTTP_422_UNPROCESSABLE_CONTENT,
    (
        "요청 검증 실패 — 두 경우 중 하나. (1) source가 알 수 없는 collector source, "
        "(2) payload 자체가 CrawlJobCreate 스키마에 안 맞음. 둘 다 ProblemDetail(Problem "
        "Details) 바디로 응답한다 — (2)는 FastAPI 자체 검증 에러 목록을 details.errors에 담는다."
    ),
)

ALREADY_RUNNING_RESPONSE: ResponsesDoc = problem_response(
    status.HTTP_409_CONFLICT,
    "같은 source에 대해 이미 진행 중인(pending/running) crawl job이 존재함 — 완료 후 재시도",
)

NOT_FOUND_RESPONSE: ResponsesDoc = problem_response(
    status.HTTP_404_NOT_FOUND,
    "job_id에 해당하는 crawl job이 crawl_jobs 컬렉션에 없음",
)
