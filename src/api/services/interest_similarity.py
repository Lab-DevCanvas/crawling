"""관심사를 정규화해 사전 벡터와 영속 질의 캐시를 비교에 사용한다."""

import unicodedata

from src.core.ports.interest_similarity import InterestEmbeddingCachePort, InterestSimilarityPort
from src.shared.errors.ai_search import (
    AIProviderError,
    AISearchLimitError,
    AISearchUnavailableError,
)


def normalize_interest(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).split()).casefold()


class InterestSimilarityService:
    def __init__(
        self,
        store: InterestSimilarityPort,
        vectors: dict[str, list[float]],
        custom: InterestEmbeddingCachePort,
    ):
        self.store = store
        self.vectors = {normalize_interest(key): vector for key, vector in vectors.items()}
        self.custom = custom

    async def related(self, seeds: list[str], ids: list[str]) -> dict[str, dict[str, float]]:
        return await self.store.related(seeds, ids) if ids else {}

    async def compare(self, interests: list[str], ids: list[str]) -> dict[str, dict[str, float]]:
        if not ids:
            return {}
        selected: dict[str, list[float]] = {}
        resolved = {}
        for original in interests:
            key = normalize_interest(original)
            if not key:
                continue
            if key not in resolved:
                vector = self.vectors.get(key)
                if vector is None and key.replace(" ", "") in ("데이터", "데이터분석"):
                    vector = self.vectors.get("데이터 분석")
                if vector is None:
                    try:
                        vector = await self.custom.interest_embedding("관심 분야: " + key)
                    except AIProviderError:
                        # 공급자 장애는 해당 관심사만 미조회로 남긴다.
                        vector = None
                    except AISearchLimitError:
                        raise
                    except Exception as exc:
                        raise AISearchUnavailableError(
                            "관심사 임베딩을 준비하지 못했습니다. 잠시 후 다시 시도해주세요."
                        ) from exc
                resolved[key] = vector
            resolved_vector = resolved[key]
            if resolved_vector is not None:
                selected[original] = resolved_vector
        if not selected:
            return {}
        return await self.store.similarities(selected, list(dict.fromkeys(ids)))
