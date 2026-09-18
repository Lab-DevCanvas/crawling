"""
`/activities` 라우터(`src/api/routers/activities.py`)의 에러 응답 문서화 상수.

역할/범위: 각 엔드포인트 데코레이터의 `responses=`에 넘기는 dict만 정의한다 — openapi.json과 FE
SDK 코드젠이 200 외 상태코드의 바디 모양(`ProblemDetail`)과 발생 조건을 알 수 있게 하는 응답 계약
메타데이터다. 실제로 이 상태코드를 만드는 곳은 `ActivityService`가 던지는 도메인 예외
(`src/api/services/activity_service.py`)와 중앙 예외 핸들러(`src/api/errors/handlers.py`)다 — 예외 조건이
바뀌면 여기 설명 문자열도 함께 고친다.
"""

from fastapi import status

from src.api.responses.common import ResponsesDoc, problem_response

INVALID_CURSOR_RESPONSE: ResponsesDoc = problem_response(
    status.HTTP_400_BAD_REQUEST,
    "cursor가 유효한 문서 식별자 형식이 아님",
)

NOT_MERGED_RESPONSE: ResponsesDoc = problem_response(
    status.HTTP_409_CONFLICT,
    "activity_id 문서가 다른 문서에 흡수된 상태가 아님(원복할 대상이 없음)",
)

INVALID_PUBLISH_STATUS_RESPONSE: ResponsesDoc = problem_response(
    status.HTTP_400_BAD_REQUEST,
    "publish_status가 PUBLISHED/REVIEW_REQUIRED/HIDDEN 중 하나가 아님",
)

NOT_FOUND_RESPONSE: ResponsesDoc = problem_response(
    status.HTTP_404_NOT_FOUND,
    "activity_id에 해당하는 문서가 common_activities 컬렉션에 없음",
)
