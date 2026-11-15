"""AI 검색 API와 도메인 계약 사이의 순수 변환."""

from dataclasses import asdict

from src.api.schemas.ai_search import AISearchRequest, AISearchResponse
from src.core.types.ai_search import SearchCommand, SearchResult


def to_search_command(request: AISearchRequest) -> SearchCommand:
    return SearchCommand(
        request.message,
        request.history,
        request.previous_result_ids,
        request.profile,
        request.filters,
        request.limit,
        request.conversation_id,
        request.message_id,
    )


def to_search_response(result: SearchResult) -> AISearchResponse:
    return AISearchResponse.model_validate(asdict(result))
