"""공개 공고의 사전 생성 관심사 벡터 비교 계약."""

from typing import Protocol


class InterestSimilarityPort(Protocol):
    async def related(self, seeds: list[str], ids: list[str]) -> dict[str, dict[str, float]]: ...

    async def similarities(
        self, vectors: dict[str, list[float]], ids: list[str]
    ) -> dict[str, dict[str, float]]: ...


class InterestEmbeddingCachePort(Protocol):
    async def interest_embedding(self, text: str) -> list[float]: ...
