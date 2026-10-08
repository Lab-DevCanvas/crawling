"""재정렬 어댑터의 실패 처리 테스트.

재정렬은 없어도 검색이 되는 경로다 — 그래서 실패가 검색 전체를 멈추지 않고, 호출부가 기존
순위로 되돌아갈 수 있어야 한다. 그 계약(실패는 항상 공급자 예외)이 이 테스트의 대상이다.
"""

import httpx
import pytest

from src.core.types.ai_search import Evidence, SearchCandidate
from src.infra.ai_ranking import GoogleReranker
from src.shared.errors.ai_search import AIProviderError

pytestmark = pytest.mark.anyio

_BASE_URL = "https://ranking.example.test/v1"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def token(monkeypatch):
    """자격증명 획득은 외부를 타므로 고정값으로 바꾼다 — 이 테스트의 관심사가 아니다."""
    import src.infra.ai_ranking as module

    async def _fixed(*_args, **_kwargs):
        return "test-token"

    monkeypatch.setattr(module.asyncio, "to_thread", _fixed, raising=True)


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


def _reranker(handler) -> GoogleReranker:
    return GoogleReranker(
        "p", "semantic-ranker-default-004", 5.0, httpx.MockTransport(handler), base_url=_BASE_URL
    )


async def test_reordered_candidates_come_back_in_the_provider_order(token):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"records": [{"id": "d1"}, {"id": "d0"}]})

    ranked = await _reranker(handler).rerank("질의", _candidates(2), 10)

    assert [c.detail_id for c in ranked] == ["d1", "d0"]


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_an_http_failure_keeps_the_status_code(token, status):
    """공통 전송이 담은 상태코드를 다시 감싸 버리지 않는다 — 버리면 로그에서 원인을 못 가린다.

    호출부는 이 예외의 **타입만** 보고 기존 순위로 되돌아가므로, 상태코드를 남겨도 동작은 같다.
    """
    with pytest.raises(AIProviderError) as caught:
        await _reranker(lambda request: httpx.Response(status)).rerank("질의", _candidates(), 10)

    assert caught.value.status_code == status


async def test_an_unexpected_response_shape_is_still_a_provider_error(token):
    """응답에 기대한 키가 없으면 그 자리에서 공급자 예외로 바꾼다 — 그대로 올라가면 호출부가
    KeyError를 처리해야 하고, 그러면 폴백이 동작하지 않는다."""
    with pytest.raises(AIProviderError):
        await _reranker(lambda request: httpx.Response(200, json={"wrong": []})).rerank(
            "질의", _candidates(), 10
        )


async def test_an_unknown_id_in_the_response_is_a_provider_error(token):
    """공급자가 보내지 않은 식별자를 돌려주면 그것을 결과로 쓸 수 없다."""
    with pytest.raises(AIProviderError):
        await _reranker(
            lambda request: httpx.Response(200, json={"records": [{"id": "없는것"}]})
        ).rerank("질의", _candidates(), 10)


async def test_a_credentials_failure_is_a_provider_error(monkeypatch):
    """자격증명을 못 얻어도 검색 전체가 멈추지 않아야 한다."""
    import src.infra.ai_ranking as module

    async def _fails(*_args, **_kwargs):
        raise RuntimeError("자격증명 없음")

    monkeypatch.setattr(module.asyncio, "to_thread", _fails, raising=True)

    with pytest.raises(AIProviderError, match="사용할 수 없습니다"):
        await _reranker(lambda request: httpx.Response(200, json={"records": []})).rerank(
            "질의", _candidates(), 10
        )


async def test_the_access_token_is_requested_with_the_platform_scope(monkeypatch):
    """자격증명 요청 범위가 틀리면 **운영에서만** 드러난다 — 권한 거부는 코드를 봐도 알 수 없다.

    자격증명 자체는 환경에 있는 것을 쓰므로 가짜로 바꾼다. 확인하는 것은 우리가 무엇을 요구하고,
    받은 토큰을 어디에 싣는지다.
    """
    import google.auth
    import google.auth.transport.requests

    asked: dict[str, object] = {}

    class _Credentials:
        # 토큰은 HTTP 헤더에 실리므로 ASCII여야 한다 — 실제 토큰도 ASCII다.
        token = "fresh-token-123"

        def refresh(self, request: object) -> None:
            asked["refreshed"] = True

    def _default(*, scopes):
        asked["scopes"] = scopes
        return _Credentials(), "project"

    monkeypatch.setattr(google.auth, "default", _default)
    monkeypatch.setattr(google.auth.transport.requests, "Request", lambda: object())

    sent: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request.headers.get("authorization"))
        return httpx.Response(200, json={"records": [{"id": "d0"}]})

    await _reranker(handler).rerank("질의", _candidates(), 10)

    assert asked["scopes"] == ["https://www.googleapis.com/auth/cloud-platform"]
    assert asked["refreshed"] is True
    assert sent == ["Bearer fresh-token-123"]
