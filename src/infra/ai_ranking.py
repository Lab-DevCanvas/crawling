"""Google Ranking API 어댑터. AI Studio 키가 아닌 Application Default Credentials를 사용한다."""

import asyncio

import httpx

from src.core.types.ai_search import SearchCandidate
from src.infra.ai_endpoints import post_json, ranking_url
from src.shared.errors.ai_search import AIProviderError


class GoogleReranker:
    def __init__(
        self,
        project: str,
        model: str,
        timeout: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.project, self.model, self.timeout = project, model, timeout
        # 전송을 주입할 수 있게 둔다 — 네트워크 없이 "무엇을 보내는가"를 테스트로 고정하기
        # 위함이다. 같은 계층의 생성 어댑터도 같은 방식을 쓴다. 주입하지 않으면 기본 전송이다.
        self.transport = transport

    async def rerank(
        self, query: str, candidates: list[SearchCandidate], limit: int
    ) -> list[SearchCandidate]:
        def token():
            import google.auth
            from google.auth.transport.requests import Request

            credentials, _ = google.auth.default(
                scopes=["https://www.googleapis.com/auth/cloud-platform"]
            )
            credentials.refresh(Request())
            return credentials.token

        try:
            async with asyncio.timeout(self.timeout):
                access_token = await asyncio.to_thread(token)
                result = await post_json(
                    ranking_url(self.project),
                    {
                        "model": self.model,
                        "query": query,
                        "topN": limit,
                        "records": [
                            {
                                "id": c.detail_id,
                                "title": c.document.get("title", ""),
                                "content": "\n".join(e.original_quote for e in c.evidence)[:3000],
                            }
                            for c in candidates
                        ],
                    },
                    headers={"Authorization": f"Bearer {access_token}"},
                    timeout=self.timeout,
                    transport=self.transport,
                    provider="Google Ranking API",
                )
                by_id = {c.detail_id: c for c in candidates}
                return [by_id[r["id"]] for r in result["records"]]
        except Exception:
            raise AIProviderError("Google Ranking API를 사용할 수 없습니다.") from None
