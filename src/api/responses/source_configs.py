"""
`/source-configs` 라우터(`src/api/routers/source_configs.py`)의 에러 응답 문서화 상수.

역할/범위: 각 엔드포인트 데코레이터의 `responses=`에 넘기는 dict만 정의한다 — openapi.json과 FE
SDK 코드젠이 200 외 상태코드의 바디 모양(`ProblemDetail`)과 발생 조건을 알 수 있게 하는 응답 계약
메타데이터다. 실제로 이 상태코드를 만드는 곳은 `SourceConfigService`가 던지는 도메인 예외
(`src/api/services/source_config_service.py`)와 중앙 예외 핸들러(`src/api/errors/handlers.py`)다 —
예외 조건이 바뀌면 여기 설명 문자열도 함께 고친다.
"""

from fastapi import status

from src.api.responses.common import ResponsesDoc, problem_response

NOT_FOUND_RESPONSE: ResponsesDoc = problem_response(
    status.HTTP_404_NOT_FOUND,
    "source_id에 해당하는 문서가 source_configs 컬렉션에 없음",
)

INVALID_COLLECTION_TYPE_RESPONSE: ResponsesDoc = problem_response(
    status.HTTP_422_UNPROCESSABLE_CONTENT,
    "collection_type이 API/STATIC_WEB/DYNAMIC_WEB/FILE 중 하나가 아님",
)

POLICY_NOT_APPROVED_RESPONSE: ResponsesDoc = problem_response(
    status.HTTP_409_CONFLICT,
    "policy_status가 APPROVED가 아니어서 활성화할 수 없음(승인된 소스만 활성화할 수 있다)",
)
