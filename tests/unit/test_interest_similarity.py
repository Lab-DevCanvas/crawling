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
