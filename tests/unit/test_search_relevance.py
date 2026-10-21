"""원문 구절 선택의 소유 관계·연속 인용·공급자 요청 계약 검증."""

import asyncio
import json

import httpx
import pytest

from src.core.services.search_policy import relevant_candidates
from src.core.services.search_relevance import GroundedRelevanceJudge
from src.core.types.ai_search import (
    FragmentSelection,
    RelevantFragment,
    SearchCommand,
    SearchIntent,
)
from src.infra.ai_google import GoogleAI
from src.shared.config import Settings
from src.shared.errors.ai_search import AIProviderError
from tests.unit.test_ai_search import candidate


class Selector:
    def __init__(self, ids):
        self.ids = ids
        self.data = None

    async def select_fragments(self, instructions, data):
        self.data = data
        return FragmentSelection([RelevantFragment(i, "직접 관련") for i in self.ids])


def test_selected_fragment_is_exact_original_and_owned_by_candidate():
    c = candidate()
    c.evidence[0].original_quote = "x" * 350 + "\nAI/IT 프로젝트 공모전\n" + "y" * 100
    selector = Selector(["c0e0p1"])
    selection = asyncio.run(
        GroundedRelevanceJudge(selector).select_relevant(
            SearchCommand("IT 공모전"), SearchIntent("IT"), [c]
        )
    )
    assert selection.selected[0].evidence_quote == c.evidence[0].original_quote[320:720]
    assert selection.selected[0].citation_ids == ["a:e"]
    assert relevant_candidates(selection, [c]) == [c]
    for fragment in selector.data["candidates"][0]["fragments"]:
        assert fragment["text"] in c.evidence[0].original_quote
        assert len(fragment["text"]) <= 400


@pytest.mark.parametrize("ids", [["invented"], ["c1e0p0"], ["c0e0p0", "c0e0p0"]])
def test_unknown_or_duplicate_fragment_rejected(ids):
    with pytest.raises(AIProviderError):
        asyncio.run(
            GroundedRelevanceJudge(Selector(ids)).select_relevant(
                SearchCommand("추천"), SearchIntent("검색"), [candidate()]
            )
        )


def test_empty_evidence_and_empty_selection():
    c = candidate()
    c.evidence[0].original_quote = "   "
    selector = Selector([])
    result = asyncio.run(
        GroundedRelevanceJudge(selector).select_relevant(
            SearchCommand("추천"), SearchIntent("검색"), [c]
        )
    )
    assert result.selected == []
    assert selector.data["candidates"][0]["fragments"] == []


def test_provider_selects_ids_instead_of_rewriting_quotes():
    def handle(request):
        payload = json.loads(request.content)
        schema = payload["generationConfig"]["responseJsonSchema"]
        assert "evidence_quote" not in json.dumps(schema)
        assert "fragment_id" in json.dumps(schema)
        assert payload["systemInstruction"]["parts"][0]["text"] == "규칙"
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {"selected": [{"fragment_id": "c0e0p0", "reason": "관련"}]}
                                    )
                                }
                            ]
                        },
                    }
                ]
            },
        )

    g = GoogleAI(
        "key",
        "model",
        "model",
        "embedding",
        2,
        1,
        httpx.MockTransport(handle),
        base_url=Settings(_env_file=None).google_generative_base_url,
    )
    result = asyncio.run(g.select_fragments("규칙", {"candidates": []}))
    assert result.selected[0].fragment_id == "c0e0p0"
