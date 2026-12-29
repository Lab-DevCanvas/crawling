"""관심사 정규화·캐시 재사용과 요청 상한을 검증한다."""

import asyncio

import pytest

from src.api.schemas.interest_similarity import InterestSimilarityRequest
from src.api.services.interest_similarity import InterestSimilarityService


def test_precomputed_and_custom_vectors_are_sent():
    class Store:
        async def similarities(self, vectors, ids):
            assert vectors == {"개발": [1.0], "새 입력": [0.5]}
            assert ids == ["a"]
            return {"a": {"개발": 0.7}}

    class Custom:
        async def interest_embedding(self, text):
            assert text == "관심 분야: 새 입력"
            return [0.5]

    service = InterestSimilarityService(Store(), {"개발": [1.0]}, Custom())
    assert asyncio.run(service.compare(["개발", "새 입력"], ["a", "a"])) == {"a": {"개발": 0.7}}
    assert asyncio.run(service.compare(["새 입력"], [])) == {}


def test_invalid_ids_rejected():
    with pytest.raises(ValueError):
        InterestSimilarityRequest(interests=["개발"], ids=["not-an-id"])
    with pytest.raises(ValueError):
        InterestSimilarityRequest(interests=["개발"], ids=["a" * 24] * 101)


def test_route_returns_similarity_contract():
    from fastapi.testclient import TestClient

    from src.api.deps import get_interest_similarity_service
    from src.api.main import app

    class Service:
        async def compare(self, interests, ids):
            return {ids[0]: {interests[0]: 0.7}}

    app.dependency_overrides[get_interest_similarity_service] = lambda: Service()
    try:
        response = TestClient(app).post(
            "/ai/interest-similarities", json={"interests": ["개발"], "ids": ["a" * 24]}
        )
        assert response.status_code == 200
        assert response.json()["similarities"]["a" * 24]["개발"] == 0.7
    finally:
        app.dependency_overrides.pop(get_interest_similarity_service, None)


def test_normalization_reuses_vectors_and_preserves_response_keys():
    calls = []

    class Custom:
        async def interest_embedding(self, text):
            calls.append(text)
            return [0.5]

    class Store:
        async def similarities(self, vectors, ids):
            assert vectors == {"ＡＩ": [1.0], "  Robot   Design ": [0.5], "robot design": [0.5]}
            return {}

    service = InterestSimilarityService(Store(), {"AI": [1.0]}, Custom())
    asyncio.run(service.compare(["ＡＩ", "  Robot   Design ", "robot design"], ["a"]))
    assert calls == ["관심 분야: robot design"]


def test_preset_vectors_and_composition_are_consistent():
    import json
    import math
    from pathlib import Path

    artifact = json.loads(
        (Path(__file__).resolve().parents[2] / "pipelines/interest_embeddings.json").read_text(
            encoding="utf-8"
        )
    )
    assert artifact["task"] == "RETRIEVAL_QUERY"
    assert artifact["queries"].keys() == artifact["vectors"].keys()
    for vector in artifact["vectors"].values():
        assert len(vector) == artifact["dimension"]
        assert math.hypot(*vector) == pytest.approx(1.0)
    for name, parts in artifact["compositions"].items():
        assert parts[0]["query"] == artifact["queries"][name]
        assert all(p["query"].strip() and p["weight"] > 0 for p in parts)
        assert sum(p["weight"] for p in parts) == pytest.approx(1.0)


def test_provider_failure_preserves_other_interests():
    from unittest.mock import AsyncMock

    from src.shared.errors.ai_search import AIProviderError

    cache = AsyncMock()
    cache.interest_embedding.side_effect = AIProviderError(status_code=402)
    store = AsyncMock()
    service = InterestSimilarityService(store, {"데이터 분석": [1.0]}, cache)
    asyncio.run(service.compare(["기타", "데이터", "데이터분석"], ["a"]))
    store.similarities.assert_awaited_once_with({"데이터": [1.0], "데이터분석": [1.0]}, ["a"])
    assert asyncio.run(service.compare(["기타"], ["a"])) == {}


def test_related_uses_index_without_embedding():
    from unittest.mock import AsyncMock

    store = AsyncMock()
    store.related.return_value = {"b": {"a": 0.8}}
    service = InterestSimilarityService(store, {}, AsyncMock())
    assert asyncio.run(service.related(["a"], ["b"])) == {"b": {"a": 0.8}}
    store.similarities.assert_not_called()
    with pytest.raises(ValueError):
        InterestSimilarityRequest(interests=[], seeds=["a" * 24] * 6, ids=[])
