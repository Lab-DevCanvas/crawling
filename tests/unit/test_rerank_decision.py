"""분류 모델의 확률로 후보를 줄 세우는 구현."""

import asyncio

import pytest

from src.core.ports.decision import NO, YES, Verdict
from src.core.services.search_rerank_decision import _KINDS, DecisionReranker, posting_card
from src.core.types.ai_search import Evidence, SearchCandidate, SearchCommand
from src.core.types.opportunity.enums import SEARCH_FILTER_CATEGORIES
from src.shared.errors.ai_search import AIProviderError


class Decision:
    """제목에 적힌 숫자를 확률로 돌려주는 가짜 결정 모델."""

    def __init__(self):
        self.calls: list[dict] = []

    async def decide(self, state, questions):
        self.calls.append(state)
        answers = {}
        for question in questions:
            likely = float(state["공고"][question.name]["제목"])
            answers[question.name] = Verdict(YES if likely >= 0.5 else NO, likely)
        return answers


def _candidate(name: str, likely: float) -> SearchCandidate:
    return SearchCandidate(name, {"_id": name, "title": str(likely)}, "v1", [])


def _rank(decision, candidates, limit=10):
    ranked = asyncio.run(DecisionReranker(decision).rerank("월세", candidates, limit))
    return [candidate.detail_id for candidate in ranked]


def test_the_most_likely_comes_first_and_ties_keep_the_earlier_order():
    candidates = [_candidate("a", 0.2), _candidate("b", 0.9), _candidate("c", 0.2)]

    assert _rank(Decision(), candidates) == ["b", "a", "c"]
    assert _rank(Decision(), candidates, limit=2) == ["b", "a"]


def test_every_candidate_is_scored_in_groups():
    """앞선 순위가 뒤로 밀어 둔 공고도 맨 앞에 설 수 있어야 한다."""
    decision = Decision()
    candidates = [_candidate(f"c{index}", 0.3) for index in range(79)] + [_candidate("last", 0.95)]

    assert _rank(decision, candidates)[0] == "last"
    assert [len(call["공고"]) for call in decision.calls] == [30, 30, 20]
    assert all(call["질문"] == "월세" for call in decision.calls)


def test_an_unlikely_posting_is_kept_below_a_likely_one():
    """한 건씩 자르지 않는다 — 낮은 확률에도 맞는 공고가 섞여 있다."""
    assert _rank(Decision(), [_candidate("a", 0.02), _candidate("b", 0.4)]) == ["b", "a"]


def test_nothing_is_returned_when_even_the_best_does_not_fit():
    assert _rank(Decision(), [_candidate("a", 0.02), _candidate("b", 0.09)]) == []
    assert _rank(Decision(), []) == []


def test_a_missing_likelihood_is_an_error_not_a_zero():
    class Silent:
        async def decide(self, state, questions):
            return {question.name: Verdict(YES, None) for question in questions}

    with pytest.raises(AIProviderError):
        _rank(Silent(), [_candidate("a", 0.5)])


def test_the_card_holds_only_what_is_known():
    stamp = "2026-01-01T00:00:00+09:00"
    evidence = [
        Evidence("a:fields", "a", None, "구조화 필드", "v1", stamp),
        Evidence("a:raw", "a", None, "본문  " * 200, "v1", stamp, kind="source_text"),
    ]
    document = {"_id": "a", "title": "월세 지원", "category": "youth-policy", "regions": ["SEOUL"]}

    card = posting_card(SearchCandidate("a", document, "v1", evidence))

    assert set(card) == {"제목", "종류", "지역", "본문"}
    assert card["종류"] == "청년정책·지원금"
    assert card["본문"].startswith("본문 본문") and len(card["본문"]) <= 300


def test_every_searchable_category_has_a_name():
    assert set(_KINDS) >= SEARCH_FILTER_CATEGORIES


def test_the_whole_search_follows_the_ranking():
    """줄 세운 순서가 카드 순서가 되고, 맞는 것이 없다는 판단은 "결과 없음"이 된다."""
    from tests.unit.test_ai_search import Backend, service

    class Fixed:
        def __init__(self, likely):
            self.likely = likely

        async def decide(self, state, questions):
            return {q.name: Verdict(YES, self.likely) for q in questions}

    command = SearchCommand("데이터 분석 공모전 추천해줘")
    found = service(Backend(), reranker=DecisionReranker(Fixed(0.9)))
    nothing = service(Backend(), reranker=DecisionReranker(Fixed(0.01)))

    assert asyncio.run(found.search(command)).results
    empty = asyncio.run(nothing.search(command))
    assert (empty.status, empty.results) == ("no_results", [])


def test_nothing_fits_is_not_a_failure_even_when_meaning_search_is_down():
    """의미 검색이 멈췄어도 후보를 보고 내린 판단이다. 다시 시도하라고 하지 않는다."""
    from tests.unit.test_ai_search import Backend, service

    class Down:
        async def embed(self, text, *, document=False):
            raise AIProviderError(status_code=402)

    class Unlikely:
        async def decide(self, state, questions):
            return {q.name: Verdict(YES, 0.01) for q in questions}

    down = Down()
    searched = service(
        Backend(), embedding=down, vector=down, reranker=DecisionReranker(Unlikely())
    )
    empty = asyncio.run(searched.search(SearchCommand("데이터 분석 공모전 추천해줘")))
    assert (empty.status, empty.results) == ("degraded", [])
    assert "찾지 못했습니다" in empty.answer


@pytest.mark.parametrize(("final", "kept"), [(False, ["a", "job"]), (True, ["a", "b"])])
def test_each_kind_keeps_a_place_unless_the_order_is_final(final, kept):
    from tests.unit.test_ai_search import Backend, candidate, service

    class Same:
        final_order = final

        async def rerank(self, query, candidates, limit):
            return candidates[:limit]

    backend = Backend()
    job = candidate("job")
    job.document["category"] = "job"
    backend.candidates = [candidate("a"), candidate("b"), job]
    found = asyncio.run(
        service(backend, reranker=Same()).search(SearchCommand("데이터 추천", limit=2))
    )
    assert [result.detail_id for result in found.results] == kept
