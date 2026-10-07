"""추천·비교·지원 계획 요청을 AI 검색 서비스로 전달한다."""

from fastapi import APIRouter, Depends

from src.api.deps import get_ai_search_service
from src.api.presenters.ai_search_presenter import to_search_command, to_search_response
from src.api.responses.ai_search import AI_SEARCH_RESPONSES
from src.api.schemas.ai_search import AISearchRequest, AISearchResponse
from src.api.services.ai_search_service import AISearchService

router = APIRouter(prefix="/ai", tags=["ai"])


@router.post("/search", response_model=AISearchResponse, responses=AI_SEARCH_RESPONSES)
async def search_ai(
    request: AISearchRequest, service: AISearchService = Depends(get_ai_search_service)
) -> AISearchResponse:
    """공개 공고를 검색하여 근거 있는 추천·비교·지원 계획을 반환한다."""
    result = await service.search(to_search_command(request))
    return to_search_response(result)
