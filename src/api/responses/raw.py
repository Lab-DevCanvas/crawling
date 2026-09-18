"""
`/raw/{source}` 라우터(`src/api/routers/raw.py`)의 에러 응답 문서화 상수.

역할/범위: 각 엔드포인트 데코레이터의 `responses=`에 넘기는 dict만 정의한다 — openapi.json과 FE
SDK 코드젠이 200 외 상태코드의 바디 모양(`ProblemDetail`)과 발생 조건을 알 수 있게 하는 응답 계약
메타데이터다. 실제로 이 상태코드를 만드는 곳은 `RawService`가 던지는 도메인 예외
(`src/api/services/raw_service.py`)와 중앙 예외 핸들러(`src/api/errors/handlers.py`)다 — 예외 조건이
바뀌면 여기 설명 문자열도 함께 고친다.
"""

from fastapi import status

from src.api.responses.common import ResponsesDoc, problem_response

NOT_FOUND_RESPONSE: ResponsesDoc = problem_response(
    status.HTTP_404_NOT_FOUND,
    "native_id에 해당하는 원본 항목이 raw_<source> 컬렉션에 없음",
)
