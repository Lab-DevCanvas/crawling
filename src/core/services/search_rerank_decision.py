"""분류 모델이 매긴 확률로 후보를 줄 세운다.

후보마다 "질문한 사람이 찾는 공고인가"를 예/아니오로 묻고 "예"의 확률이 큰 순서로 놓는다. 글을
쓰지 않는 모델이라 후보 80건을 1~2초에 볼 수 있고, 그래서 앞선 순위가 뒤로 밀어 둔 공고까지
다시 본다.

확률이 낮은 후보를 한 건씩 버리지는 않는다. 낮은 확률에도 맞는 공고가 섞여 있어 자르면 놓치는
것이 더 많다. 대신 **가장 높은 확률조차 바닥이면** 찾는 공고가 없다고 보고 아무것도 돌려주지 않는다.
"""

import asyncio
import re

from src.core.ports.decision import DecisionPort, YesNo
from src.core.types.ai_search import SearchCandidate
from src.shared.errors.ai_search import AIProviderError

#: 한 번의 호출로 묻는 후보 수. 더 묶으면 후보끼리 섞여 판단이 흐려진다.
_BATCH = 30

#: 다시 볼 후보 수. 앞선 검색기 둘이 낼 수 있는 최대이고, 20·40·60보다 나았다.
_DEPTH = 80

#: 가장 나은 후보의 확률이 이보다 낮으면 찾는 공고가 없는 것으로 본다.
_NOTHING_FITS = 0.1

_KINDS = {
    "contest": "공모전·경진대회",
    "activity": "대외활동·프로그램",
    "job": "채용·일자리",
    "internship": "인턴·현장실습",
    "scholarship": "장학금",
    "youth-policy": "청년정책·지원금",
    "government-policy": "정부정책·지원금",
    "housing": "주거·임대",
    "startup-support": "창업 지원",
}

_FITS = (
    "공고의 주제와 종류가 모두 질문이 찾는 것이고, 질문이 말한 지역·대상·조건에도 어긋나지 않는다"
)
_MISSES = "주제나 종류가 다르거나, 다른 지역·다른 대상 전용이거나, 낱말만 겹친다"


def posting_card(candidate: SearchCandidate) -> dict[str, object]:
    """판단에 쓰는 만큼만 추린 공고 한 장. 빈 항목은 뺀다."""
    document = candidate.document
    body = next((e.original_quote for e in candidate.evidence if e.kind == "source_text"), "")
    card = {
        "제목": document.get("title"),
        "기관": (document.get("organization") or {}).get("name"),
        "종류": _KINDS.get(document.get("category") or ""),
        "지역": document.get("regions"),
        "대상": str(document.get("eligibility_description") or "")[:200],
        "요약": str(document.get("summary") or "")[:200],
        "본문": re.sub(r"\s+", " ", body)[:300],
    }
    return {name: value for name, value in card.items() if value}


class DecisionReranker:
    """`RerankerPort` 구현. 확률이 같으면 앞선 순위를 지킨다."""

    final_order = True

    def __init__(self, decision: DecisionPort):
        self.decision = decision

    async def _likelihoods(self, query: str, batch: list[SearchCandidate]) -> list[float]:
        names = [f"p{index}" for index in range(len(batch))]
        questions = tuple(
            YesNo(name, f"`공고.{name}`이 `질문`을 쓴 사람이 찾는 공고인가?", _FITS, _MISSES)
            for name in names
        )
        cards = {name: posting_card(c) for name, c in zip(names, batch, strict=True)}
        verdicts = await self.decision.decide({"질문": query, "공고": cards}, questions)
        likelihoods = [verdicts[name].confidence for name in names]
        if any(value is None for value in likelihoods):
            raise AIProviderError("후보의 확률을 받지 못했습니다.")
        return [value for value in likelihoods if value is not None]

    async def rerank(
        self, query: str, candidates: list[SearchCandidate], limit: int
    ) -> list[SearchCandidate]:
        pool = candidates[:_DEPTH]
        batches = [pool[start : start + _BATCH] for start in range(0, len(pool), _BATCH)]
        scored = await asyncio.gather(*(self._likelihoods(query, batch) for batch in batches))
        likelihoods = [value for batch in scored for value in batch]
        if not likelihoods or max(likelihoods) < _NOTHING_FITS:
            return []
        order = sorted(range(len(pool)), key=lambda index: -likelihoods[index])
        return [pool[index] for index in order[:limit]]
