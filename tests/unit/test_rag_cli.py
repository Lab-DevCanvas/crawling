"""RAG CLI의 제한·출력·실패 처리를 외부 호출 없이 검증한다."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from scripts import preview_search_facts, verify_ai_local
from src.core.types.search_facts import SearchFacts


def test_preview_limit_and_no_write_to_source(tmp_path, monkeypatch):
    input_path, output_path = tmp_path / "input.json", tmp_path / "output.json"
    content = json.dumps([{"detail_id": "a", "source_version": "v", "text": "원문"}] * 2)
    input_path.write_text(content)

    class Model:
        async def extract_search_facts(self, text):
            assert text == "원문"
            return SearchFacts()

    async def no_wait(_):
        pass

    monkeypatch.setattr(preview_search_facts, "get_settings", MagicMock())
    monkeypatch.setattr(preview_search_facts, "GoogleAI", lambda *args, **kwargs: Model())
    monkeypatch.setattr(preview_search_facts.asyncio, "sleep", no_wait)
    asyncio.run(preview_search_facts.main(input_path, output_path, 1))
    rows = json.loads(output_path.read_text())
    assert len(rows) == 1 and rows[0]["status"] == "preview_only"
    assert rows[0]["validated"]["requires_semantic_review"]
    assert input_path.read_text() == content


def test_three_turn_verifier_uses_returned_ids(monkeypatch):
    requests = []

    class Client:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def post(self, url, json):
            requests.append(json)
            mode = ["recommend", "compare", "plan"][len(requests) - 1]
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "mode": mode,
                    "status": "ok",
                    "retrieval_mode": "hybrid",
                    "results": [{"detail_id": "a"}],
                    "comparisons": [1, 2],
                    "plan": [1],
                    "answer": "근거 답변",
                },
            )

    monkeypatch.setattr(verify_ai_local.httpx, "Client", Client)
    verify_ai_local.main("http://localhost:8000")
    assert requests[1]["previous_result_ids"] == ["a"]
    with pytest.raises(SystemExit):
        verify_ai_local.main("https://example.com")
