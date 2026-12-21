"""탐색용 분류 목록과 공개 공고 수를 제공한다."""

from fastapi import APIRouter, Depends

from src.api.deps import get_activity_service
from src.api.presenters.activity_presenter import to_categories_response
from src.api.schemas.activity import CategoriesResponse
from src.api.services.activity_service import ActivityService

router = APIRouter(prefix="/categories", tags=["activities"])


@router.get("", response_model=CategoriesResponse)
def list_categories(service: ActivityService = Depends(get_activity_service)) -> CategoriesResponse:
    """대분류별 공개 공고 수와 중분류별 건수. 한 공고가 여러 중분류에 포함될 수 있다."""
    return to_categories_response(service.category_counts())
