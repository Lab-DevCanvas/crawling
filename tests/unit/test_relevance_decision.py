"""분류 모델로 관련성을 판정하는 세 전략.

## 무엇을 고정하는가

1. **한 번의 호출로 후보 전체를 묻는다.** 한 건씩 물으면 이 모델을 쓰는 이유(비용·지연)가
   사라지는데, 그 퇴행은 결과가 같아서 눈에 띄지 않는다.
2. **선택지 밖의 답은 거절한다.** 서버가 추측해 메우면 그 추측이 판정 결과가 된다.
3. **원문 대조를 포기한 전략은 그 사실을 스스로 말한다.** 조용히 느슨해지는 것과 다르다.
4. **스위치나 키가 없으면 조립이 거절한다.** 폴백하면 판정이 사라진 다른 조합이 돈다.
"""

import asyncio

import pytest

from src.core.ports.decision import Verdict
from src.core.services.search_relevance_decision import (
    BinaryDecisionJudge,
    FragmentDecisionJudge,
    TwoStageJudge,
)
from src.core.types.ai_search import (
    Evidence,
    RelevanceSelection,
    RelevantCandidate,
    SearchCandidate,
    SearchCommand,
    SearchIntent,
)
from src.shared.errors.ai_search import AIProviderError


class Decision:
    """받은 질문을 적어 두는 가짜 결정 모델."""

    def __init__(self, answer):
        self.answer = answer
        self.calls: list[tuple[str, tuple]] = []

    async def decide(self, state, questions):
        self.calls.append((state, questions))
        return {
            question.name: Verdict(self.answer(question), confidence=0.99) for question in questions
        }


def _candidate(detail_id: str, text: str = "청년 월세 지원 공고입니다.") -> SearchCandidate:
    stamp = "2026-01-01T00:00:00+09:00"
    evidence = [Evidence(f"{detail_id}:fields", detail_id, None, text, "v1", stamp)]
    return SearchCandidate(detail_id, {"_id": detail_id}, "v1", evidence)


def _run(judge, candidates):
    return asyncio.run(
        judge.select_relevant(SearchCommand("월세 지원"), SearchIntent("월세"), candidates)
    )


def test_all_candidates_are_asked_in_one_call():
    """후보 열 건이 호출 한 번 — 이 전략을 쓰는 이유가 여기 있다."""
    decision = Decision(lambda question: "적합")
    candidates = [_candidate(f"c{index}") for index in range(10)]

    _run(BinaryDecisionJudge(decision), candidates)

    assert len(decision.calls) == 1
    assert len(decision.calls[0][1]) == 10


def test_the_binary_judge_declares_it_cannot_ground_its_answer():
    """원문 대조를 포기했다는 사실이 **선택과 함께** 흘러가야 한다."""
    decision = Decision(lambda question: "적합" if question.name.endswith("0") else "부적합")

    selection = _run(BinaryDecisionJudge(decision), [_candidate("a"), _candidate("b")])

    assert [item.detail_id for item in selection.selected] == ["a"]
    assert selection.grounded is False


def test_the_fragment_judge_keeps_the_quote_check_alive():
    """구절을 **고르게** 하면 서버가 원문을 복원할 수 있다 — 대조가 유지된다."""
    chosen: dict[str, str] = {}

    def answer(question):
        option = next(value for value in question.options if value != "부적합")
        chosen[question.name] = option
        return option

    decision = Decision(answer)
    candidate = _candidate("a")

    selection = _run(FragmentDecisionJudge(decision), [candidate])
    item = selection.selected[0]

    assert selection.grounded is True
    assert item.citation_ids == ["a:fields"]
    # 인용은 모델이 쓴 글이 아니라 **원문의 부분 문자열**이어야 한다.
    assert item.evidence_quote in candidate.evidence[0].original_quote


def test_a_fragment_outside_the_options_is_refused():
    """모델이 없는 ID를 돌려주면 그 판정은 쓸 수 없다."""
    decision = Decision(lambda question: "없는-구절")

    with pytest.raises(AIProviderError):
        _run(FragmentDecisionJudge(decision), [_candidate("a")])


def test_a_candidate_without_evidence_is_not_asked():
    """선택지가 하나뿐인 질문은 "판정했다"는 모양만 만든다."""
    decision = Decision(lambda question: "부적합")
    empty = SearchCandidate("a", {"_id": "a"}, "v1", [])

    selection = _run(FragmentDecisionJudge(decision), [empty])

    assert selection.selected == []
    assert decision.calls == []


def test_the_two_stage_judge_only_forwards_survivors():
    """걸러낸 뒤 **통과분만** 기존 판정기가 본다 — 생성 모델의 입력량이 줄어든다."""
    seen: list[list[str]] = []

    class Grounded:
        async def select_relevant(self, command, intent, candidates):
            seen.append([c.detail_id for c in candidates])
            return RelevanceSelection(
                [RelevantCandidate(c.detail_id, [], "이유", "") for c in candidates]
            )

    decision = Decision(lambda question: "적합" if question.name.endswith("0") else "부적합")
    judge = TwoStageJudge(BinaryDecisionJudge(decision), Grounded())

    selection = _run(judge, [_candidate("a"), _candidate("b")])

    assert seen == [["a"]]
    assert [item.detail_id for item in selection.selected] == ["a"]
    # 걸러낸 뒤 남은 것이 없으면 기존 판정기를 부르지 않는다(공짜가 아닌 호출이다).
    seen.clear()
    none_pass = TwoStageJudge(BinaryDecisionJudge(Decision(lambda q: "부적합")), Grounded())
    assert _run(none_pass, [_candidate("a")]).selected == []
    assert seen == []


def test_assembly_refuses_when_the_switch_or_key_is_missing(monkeypatch, fake_db):
    """폴백하면 **판정이 사라진 다른 조합**이 돌고, 평가는 그것을 모른다."""
    from src.api import deps
    from src.shared.config import get_settings
    from src.shared.errors.ai_search import SearchVariantSetupError

    monkeypatch.setenv("AI_SEARCH_ENABLED", "true")
    monkeypatch.setenv("AI_VECTOR_ENABLED", "true")
    monkeypatch.setenv("AI_POSTGRES_DSN", "postgresql://x/y")
    monkeypatch.setenv("SEARCH_VARIANT", "decision-fragment")

    monkeypatch.delenv("DECISION_ENABLED", raising=False)
    get_settings.cache_clear()
    with pytest.raises(SearchVariantSetupError, match="DECISION_ENABLED"):
        deps.get_ai_search_service(fake_db)

    monkeypatch.setenv("DECISION_ENABLED", "true")
    monkeypatch.setenv("DECISION_API_KEY", "")
    get_settings.cache_clear()
    with pytest.raises(SearchVariantSetupError, match="DECISION_API_KEY"):
        deps.get_ai_search_service(fake_db)

    get_settings.cache_clear()


def test_an_ungrounded_selection_survives_the_shared_policy_end_to_end():
    """**가장 위험한 경로**: 근거를 댈 수 없는 선택이 공유 정책을 지나 카드가 되는 길.

    그 정책은 인용과 원문 대조를 요구하므로, 적합·부적합만 받는 판정의 결과는 거기서 전부
    떨어질 수 있다 — 그러면 그 조합은 **항상 빈 결과**를 내면서 "관련된 후보가 없다"로 보인다.
    조합을 고를 수 있게 만든 의미가 사라지는 실패이고, 전략 단위 시험으로는 보이지 않는다.
    """
    from tests.unit.test_ai_search import Backend, service

    backend = Backend()
    judge = BinaryDecisionJudge(Decision(lambda question: "적합"))
    built = service(backend, relevance=judge)

    result = asyncio.run(built.search(SearchCommand("데이터 분석 공모전 추천해줘")))

    assert result.status == "ok"
    assert result.results, "근거를 댈 수 없는 판정의 결과가 공유 정책에서 전부 떨어졌다"


def test_a_grounded_selection_with_an_invented_quote_is_still_rejected():
    """느슨해진 것이 **그 전략에만** 적용되는지 본다 — 기존 판정의 방어는 그대로여야 한다."""
    from src.core.services.search_policy import relevant_candidates
    from src.core.types.ai_search import Evidence

    stamp = "2026-01-01T00:00:00+09:00"
    candidate = SearchCandidate(
        "a", {"_id": "a"}, "v1", [Evidence("a:fields", "a", None, "실제 원문", "v1", stamp)]
    )
    invented = RelevanceSelection(
        [RelevantCandidate("a", ["a:fields"], "이유", "원문에 없는 인용")]
    )

    with pytest.raises(AIProviderError):
        relevant_candidates(invented, [candidate], "질문")


def test_every_option_the_model_may_pick_is_shown_in_the_state():
    """**이 시험이 없어서 치명 결함이 통과했다.**

    선택지가 구절 ID인데 상태에 그 ID가 실리지 않으면, 모델은 무엇을 고르는지 모른 채 고른다.
    그런데 서버가 그 ID로 복원한 인용은 정의상 원문의 부분 문자열이라 **대조가 절대 실패하지
    않는다** — "원문 대조가 유지된다"는 조합이 사실상 무작위를 통과시키면서 모든 시험이 통과했다.

    그래서 두 가지를 고정한다: 선택지로 줄 모든 ID가 상태에 적혀 있고, 그 ID가 가리키는 글도
    상태에 적혀 있다.
    """
    long_text = "가" * 600 + "정답은 여기 있다" + "나" * 2000
    candidate = _candidate("a", long_text)
    judge = FragmentDecisionJudge(Decision(lambda question: question.options[0]))

    fragments = {0: judge._fragments(candidate)}
    state = judge._state(SearchCommand("질문"), SearchIntent("의도"), fragments)

    assert fragments[0], "조각이 하나도 만들어지지 않았다"
    for fragment_id, (_, quote) in fragments[0].items():
        assert fragment_id in state, f"{fragment_id}가 상태에 없다 — 모델이 뜻을 모르고 고른다"
        assert quote in state, f"{fragment_id}가 가리키는 글이 상태에 없다"


def test_the_state_and_the_options_stay_the_same_set():
    """보여 주지 않은 글을 가리키는 ID를 선택지에 두면, 모델이 모르는 것을 고르게 된다."""
    judge = FragmentDecisionJudge(Decision(lambda question: question.options[-1]))
    candidate = _candidate("a", "본문 " * 900)

    asked: list[tuple] = []

    class Spy:
        async def decide(self, state, questions):
            asked.append((state, questions))
            return {q.name: Verdict(q.options[-1]) for q in questions}

    judge = FragmentDecisionJudge(Spy())
    _run(judge, [candidate])

    state, questions = asked[0]
    for question in questions:
        for option in question.options:
            if option == "부적합":
                continue
            assert option in state
