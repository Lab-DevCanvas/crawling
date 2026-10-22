"""AI 검색 오류의 OpenAPI 문서화."""

from src.api.responses.common import problem_response

AI_SEARCH_RESPONSES = {
    200: {
        "description": "JSON 최종 결과 또는 Accept: text/event-stream 요청 시 progress/result/error SSE",
        "content": {"text/event-stream": {"schema": {"type": "string"}}},
    },
    **problem_response(422, "입력 길이·대화·공고 참조 형식 오류"),
    **problem_response(429, "로컬 파일럿 호출/동시성 한도 초과"),
    **problem_response(503, "기능 비활성·공급자/검색 장애·시간 초과"),
}
