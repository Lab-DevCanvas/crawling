"""관심사와 공고의 유사도 일괄 조회 스키마."""

from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

Interest = Annotated[str, StringConstraints(min_length=1, max_length=40)]
ActivityId = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{24}$")]


class InterestSimilarityRequest(BaseModel):
    seeds: list[ActivityId] = Field(default_factory=list, max_length=5)
    interests: list[Interest] = Field(max_length=30)
    ids: list[ActivityId] = Field(max_length=100)


class InterestSimilarityResponse(BaseModel):
    similarities: dict[str, dict[str, float]]
