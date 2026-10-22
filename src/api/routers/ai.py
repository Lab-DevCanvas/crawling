"""추천·비교·지원 계획 요청을 AI 검색 서비스로 전달한다."""

from fastapi import APIRouter, Depends, Header
from starlette.responses import StreamingResponse

from src.api.deps import get_ai_search_service
from src.api.presenters.ai_search_presenter import to_search_command, to_search_response
from src.api.responses.ai_search import AI_SEARCH_RESPONSES
from src.api.schemas.ai_search import AISearchRequest, AISearchResponse
from src.api.services.ai_search_service import AISearchService
from src.api.streams.ai_search import search_stream

router = APIRouter(prefix="/ai", tags=["ai"])


@router.post("/search", response_model=AISearchResponse, responses=AI_SEARCH_RESPONSES)
async def search_ai(
    request: AISearchRequest,
    service: AISearchService = Depends(get_ai_search_service),
    accept: str = Header(default="application/json"),
) -> AISearchResponse | StreamingResponse:
    """공개 공고를 검색하여 근거 있는 추천·비교·지원 계획을 반환한다."""
    if "text/event-stream" in accept:
        return search_stream(service, to_search_command(request))
    result = await service.search(to_search_command(request))
    return to_search_response(result)
