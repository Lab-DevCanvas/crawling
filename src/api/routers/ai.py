"""추천·비교·지원 계획 요청을 AI 검색 서비스로 전달한다."""

from fastapi import APIRouter, Depends, Header, Request
from starlette.responses import StreamingResponse

from src.api.deps import get_ai_search_service, get_interest_similarity_service
from src.api.errors.handlers import report_stream_error
from src.api.middleware.correlation import get_correlation_id
from src.api.presenters.ai_search_presenter import to_search_command, to_search_response
from src.api.presenters.interest_similarity import to_similarity_response
from src.api.responses.ai_search import AI_SEARCH_RESPONSES
from src.api.schemas.ai_search import AISearchRequest, AISearchResponse
from src.api.schemas.interest_similarity import (
    InterestSimilarityRequest,
    InterestSimilarityResponse,
)
from src.api.services.ai_search_service import AISearchService
from src.api.services.interest_similarity import InterestSimilarityService
from src.api.streams.ai_search import search_stream

router = APIRouter(prefix="/ai", tags=["ai"])


@router.post("/search", response_model=AISearchResponse, responses=AI_SEARCH_RESPONSES)
async def search_ai(
    request: AISearchRequest,
    http_request: Request,
    service: AISearchService = Depends(get_ai_search_service),
    accept: str = Header(default="application/json"),
) -> AISearchResponse | StreamingResponse:
    """공개 공고를 검색하여 근거 있는 추천·비교·지원 계획을 반환한다."""
    if "text/event-stream" in accept:
        return search_stream(
            service,
            to_search_command(request),
            get_correlation_id(http_request),
            on_error=lambda exc: report_stream_error(http_request, exc),
        )
    result = await service.search(
        to_search_command(request), request_id=get_correlation_id(http_request)
    )
    if result.fault is not None:
        report_stream_error(http_request, result.fault)
    return to_search_response(result)


@router.post(
    "/interest-similarities",
    response_model=InterestSimilarityResponse,
    responses=AI_SEARCH_RESPONSES,
)
async def interest_similarities(
    request: InterestSimilarityRequest,
    service: InterestSimilarityService = Depends(get_interest_similarity_service),
) -> InterestSimilarityResponse:
    """공개 공고와 사전 생성 관심사 벡터의 유사도를 조회한다."""
    if request.seeds:
        return to_similarity_response(await service.related(request.seeds, request.ids))
    result = await service.compare(request.interests, request.ids)
    return to_similarity_response(result)
