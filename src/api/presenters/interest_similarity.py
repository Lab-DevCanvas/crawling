"""관심사 비교 결과를 응답 계약으로 변환한다."""

from src.api.schemas.interest_similarity import InterestSimilarityResponse


def to_similarity_response(values: dict[str, dict[str, float]]) -> InterestSimilarityResponse:
    return InterestSimilarityResponse(similarities=values)
