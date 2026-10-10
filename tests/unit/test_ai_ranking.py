"""선택적 Ranking API의 순위 복원과 인증/응답 실패 경계를 검증한다.

재정렬은 없어도 검색이 되는 경로다 — 그래서 실패가 검색 전체를 멈추지 않고, 호출부가 기존
순위로 되돌아갈 수 있어야 한다. 그 계약(실패는 항상 공급자 예외)이 이 파일의 대상이다.

전송은 어댑터에 주입한다. 예전에는 `httpx.AsyncClient`를 전역으로 바꿔 끼웠는데, 어댑터가
전송을 직접 받게 된 뒤에는 그 방식이 같은 키워드를 두 번 넘기게 되어 쓸 수 없다. 주입이 더
좁기도 하다 — 다른 테스트가 쓰는 전송까지 건드리지 않는다.
"""

import asyncio
import json
from unittest.mock import MagicMock

import google.auth
import httpx
import pytest

from src.core.types.ai_search import Evidence, SearchCandidate
from src.infra.ai_ranking import GoogleReranker
from src.shared.config import Settings
from src.shared.errors.ai_search import AIProviderError

# 주소는 설정 기본값을 쓴다 — 가짜 주소를 넣으면 "실제로 어디로 보내는가"를 확인하지 못한다.
_BASE_URL = Settings(_env_file=None).google_ranking_base_url


def _reranker(handler, *, base_url: str = _BASE_URL, timeout: float = 3) -> GoogleReranker:
    return GoogleReranker(
        "project", "model", timeout, httpx.MockTransport(handler), base_url=base_url
    )


# ---------------------------------------------------------------------------
# 요청 계약과 실패 경계 — 성공·알 수 없는 식별자·공급자 거부를 한 번에 본다
# ---------------------------------------------------------------------------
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

    reranker = _reranker(handle)
    if kind == "ok":
        assert asyncio.run(reranker.rerank("data", candidates, 2)) == list(reversed(candidates))
    else:
        with pytest.raises(AIProviderError):
            asyncio.run(reranker.rerank("data", candidates, 2))
    credentials.refresh.assert_called_once()


# ---------------------------------------------------------------------------
# 실패를 공급자 예외로 바꾸는 계약
# ---------------------------------------------------------------------------
@pytest.fixture
def token(monkeypatch):
    """자격증명 획득은 외부를 타므로 고정값으로 바꾼다 — 그 획득 자체는 여기 관심사가 아니다."""
    credentials = MagicMock(token="test-token")
    monkeypatch.setattr(google.auth, "default", lambda **kwargs: (credentials, "project"))
    return credentials


def _candidates(count: int = 1) -> list[SearchCandidate]:
    return [
        SearchCandidate(
            detail_id=f"d{index}",
            document={"title": "제목"},
            source_version="v1",
            evidence=[
                Evidence(
                    evidence_id=f"e{index}",
                    opportunity_id=f"o{index}",
                    source_url=None,
                    original_quote="근거",
                    source_version="v1",
                    verified_at="2026-01-01",
                )
            ],
        )
        for index in range(count)
    ]


@pytest.mark.parametrize("status", [429, 500, 503])
def test_an_http_failure_keeps_the_status_code(token, status):
    """공통 전송이 담은 상태코드를 다시 감싸 버리지 않는다 — 버리면 로그에서 원인을 못 가린다.

    호출부는 이 예외의 **타입만** 보고 기존 순위로 되돌아가므로, 상태코드를 남겨도 동작은 같다.
    """
    with pytest.raises(AIProviderError) as caught:
        asyncio.run(
            _reranker(lambda request: httpx.Response(status)).rerank("질의", _candidates(), 10)
        )

    assert caught.value.status_code == status


def test_an_unexpected_response_shape_is_still_a_provider_error(token):
    """응답에 기대한 키가 없으면 그 자리에서 공급자 예외로 바꾼다 — 그대로 올라가면 호출부가
    KeyError를 처리해야 하고, 그러면 폴백이 동작하지 않는다."""
    with pytest.raises(AIProviderError):
        asyncio.run(
            _reranker(lambda request: httpx.Response(200, json={"wrong": []})).rerank(
                "질의", _candidates(), 10
            )
        )


def test_a_credentials_failure_is_a_provider_error(monkeypatch):
    """자격증명을 못 얻어도 검색 전체가 멈추지 않아야 한다."""

    def _fails(**kwargs):
        raise RuntimeError("자격증명 없음")

    monkeypatch.setattr(google.auth, "default", _fails)

    with pytest.raises(AIProviderError, match="사용할 수 없습니다"):
        asyncio.run(
            _reranker(lambda request: httpx.Response(200, json={"records": []})).rerank(
                "질의", _candidates(), 10
            )
        )


def test_long_evidence_is_truncated_at_a_fixed_length(token):
    """이 길이는 공급자에게 보내는 요청의 크기를 정한다. 조용히 늘면 비용과 지연이 함께 늘고,
    줄면 근거가 잘려 답의 품질이 떨어진다."""
    long_quote = "근" * 4000
    sent: list[str] = []

    def handle(request):
        sent.append(json.loads(request.content)["records"][0]["content"])
        return httpx.Response(200, json={"records": [{"id": "d0"}]})

    candidates = _candidates()
    candidates[0].evidence[0].original_quote = long_quote

    asyncio.run(_reranker(handle).rerank("질의", candidates, 10))

    assert len(sent[0]) == 3000
    assert long_quote.startswith(sent[0])


def test_the_base_url_comes_from_configuration(token):
    """주소를 설정에서 받는다 — 통하지 않으면 주소를 설정으로 옮긴 일이 장식에 그친다."""
    seen: list[str] = []

    def handle(request):
        seen.append(str(request.url))
        return httpx.Response(200, json={"records": [{"id": "d0"}]})

    asyncio.run(
        _reranker(handle, base_url="https://proxy.example.test/v9").rerank(
            "질의", _candidates(), 10
        )
    )

    assert seen[0].startswith("https://proxy.example.test/v9/projects/project")
