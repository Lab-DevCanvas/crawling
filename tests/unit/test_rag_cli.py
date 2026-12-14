"""RAG CLI의 제한·출력·실패 처리를 외부 호출 없이 검증한다."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from scripts import preview_search_facts, verify_ai_local
from src.core.types.search_facts import SearchFacts


def test_vector_index_cli_uses_configured_generation(monkeypatch, capsys):
    from scripts import build_vector_index

    settings = SimpleNamespace(
        ai_postgres_dsn="local", search_index_generation="active", search_variant="test"
    )
    monkeypatch.setattr(build_vector_index, "load_env_file", lambda: None)
    monkeypatch.setattr(build_vector_index, "force_utf8_output", lambda: None)
    monkeypatch.setattr(build_vector_index, "get_settings", lambda: settings)
    monkeypatch.setattr(
        build_vector_index,
        "index_settings_or_exit",
        lambda name: SimpleNamespace(model="model", dimension=768, chunker="char-v1"),
    )
    factory = MagicMock()
    factory.return_value.build_vector_index.return_value = "index-name"
    monkeypatch.setattr(build_vector_index, "SearchIndexRepository", factory)
    build_vector_index.main([])
    # 자른 방식도 **넘겨야 한다** — 넘기지 않으면 다른 전략으로 만든 세대를 가리키게 되어,
    # 그 세대에는 조회 인덱스를 만들 수 없다(아무것도 실패하지 않고 인덱스만 생기지 않는다).
    factory.assert_called_once_with("local", "active", "model", 768, "char-v1")
    assert "index-name" in capsys.readouterr().out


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

    # 변형 이름은 모의하지 않는다 — 빈 값이면 선언의 기본값을 쓴다. 모의한 객체를 그대로
    # 넘기면 "그런 이름의 변형이 없다"로 거절되고, 그 실패는 이 테스트가 보려는 것이 아니다.
    settings = MagicMock()
    settings.return_value.search_variant = ""
    monkeypatch.setattr(preview_search_facts, "get_settings", settings)
    monkeypatch.setattr(preview_search_facts, "GoogleAI", lambda *args, **kwargs: Model())
    monkeypatch.setattr(preview_search_facts.asyncio, "sleep", no_wait)
    asyncio.run(preview_search_facts.main(input_path, output_path, 1))
    rows = json.loads(output_path.read_text(encoding="utf-8"))
    assert len(rows) == 1 and rows[0]["status"] == "preview_only"
    assert rows[0]["validated"]["requires_semantic_review"]
    assert input_path.read_text(encoding="utf-8") == content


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


@pytest.mark.parametrize("failure", [None, "initialize", "verify_ready", "warm_vector_index"])
def test_prepare_search_db_checks_schema_and_generation_without_building_index(
    monkeypatch, capsys, failure
):
    from scripts import build_vector_index

    settings = SimpleNamespace(
        ai_postgres_dsn="local",
        search_index_generation="active",
        search_variant="",
        ai_search_enabled=True,
        ai_vector_enabled=True,
    )
    monkeypatch.setattr(build_vector_index, "load_env_file", lambda: None)
    monkeypatch.setattr(build_vector_index, "get_settings", lambda: settings)
    factory = MagicMock()
    monkeypatch.setattr(build_vector_index, "SearchIndexRepository", factory)
    repo = factory.return_value
    repo.warm_vector_index.return_value = 10
    if failure:
        getattr(repo, failure).side_effect = ValueError("secret connection")
        with pytest.raises(SystemExit, match="검색 DB 준비 실패: ValueError") as error:
            build_vector_index.main(["--prepare-only"])
        assert "secret" not in str(error.value)
    else:
        build_vector_index.main(["--prepare-only"])
        assert [c[0] for c in repo.mock_calls] == [
            "initialize",
            "verify_ready",
            "warm_vector_index",
        ]
        assert "검증 완료" in capsys.readouterr().out
    repo.build_vector_index.assert_not_called()
