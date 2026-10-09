"""선택적 Ranking API의 순위 복원과 인증/응답 실패 경계를 검증한다."""

import asyncio
import json
from unittest.mock import MagicMock

import google.auth
import httpx
import pytest

from src.core.types.ai_search import Evidence, SearchCandidate
from src.infra.ai_ranking import GoogleReranker
from src.shared.errors.ai_search import AIProviderError


@pytest.mark.parametrize("kind", ["ok", "unknown_id", "unavailable"])
def test_ranking_rest_contract_and_failure(monkeypatch, kind):
    credentials = MagicMock(token="test-token")
    monkeypatch.setattr(google.auth, "default", lambda **kwargs: (credentials, "project"))
    candidates = [
        SearchCandidate(i, {"title": i}, "v", [Evidence(i + ":e", i, None, "text", "v", "")])
        for i in ["a", "b"]
    ]

    def handle(request):
        payload = json.loads(request.content)
        assert payload["query"] == "data"
        assert payload["topN"] == 2
        assert payload["records"][0]["content"] == "text"
        assert request.headers["Authorization"] == "Bearer test-token"
        if kind == "unavailable":
            return httpx.Response(503)
        return httpx.Response(
            200, json={"records": [{"id": "b" if kind == "ok" else "unknown"}, {"id": "a"}]}
        )

    client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: client(transport=httpx.MockTransport(handle), **kwargs),
    )
    reranker = GoogleReranker("project", "model", 3)
    if kind == "ok":
        assert asyncio.run(reranker.rerank("data", candidates, 2)) == list(reversed(candidates))
    else:
        with pytest.raises(AIProviderError):
            asyncio.run(reranker.rerank("data", candidates, 2))
    credentials.refresh.assert_called_once()
