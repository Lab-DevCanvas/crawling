"""Google Ranking API 어댑터. AI Studio 키가 아닌 Application Default Credentials를 사용한다."""

import asyncio

import httpx

from src.core.types.ai_search import SearchCandidate
from src.shared.errors.ai_search import AIProviderError


class GoogleReranker:
    def __init__(self, project: str, model: str, timeout: float):
        self.project, self.model, self.timeout = project, model, timeout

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
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.post(
                        "https://discoveryengine.googleapis.com/v1/projects/"
                        + self.project
                        + "/locations/global/rankingConfigs/default_ranking_config:rank",
                        headers={"Authorization": f"Bearer {access_token}"},
                        json={
                            "model": self.model,
                            "query": query,
                            "topN": limit,
                            "records": [
                                {
                                    "id": c.detail_id,
                                    "title": c.document.get("title", ""),
                                    "content": "\n".join(e.original_quote for e in c.evidence)[
                                        :3000
                                    ],
                                }
                                for c in candidates
                            ],
                        },
                    )
                    response.raise_for_status()
                    by_id = {c.detail_id: c for c in candidates}
                    return [by_id[r["id"]] for r in response.json()["records"]]
        except Exception:
            raise AIProviderError("Google Ranking API를 사용할 수 없습니다.") from None
