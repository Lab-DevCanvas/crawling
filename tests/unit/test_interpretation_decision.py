"""분류 모델로 질문을 해석하는 두 전략.

가장 위험한 자리는 **낱말**이다. 낱말 검색기는 낱말이 없으면 조회로 떨어져 최신 N건을
돌려주므로, 낱말을 뽑지 못하면 검색이 조용히 "목록"이 된다 — 결과만 보면 드러나지 않고,
단계별 후보 수도 평소와 비슷하게 나온다.
"""

import asyncio

import pytest

from src.core.ports.decision import NO, YES, Verdict, YesNo
from src.core.services.search_interpretation_decision import (
    _CATEGORY_MEANINGS,
    _MAX_TOPICS,
    DecisionInterpreter,
    DecisionWithGeneratedQuery,
    _topics,
    rule_keywords,
)
from src.core.types.ai_search import SearchCommand, SearchFilters, SearchIntent
from src.core.types.opportunity.enums import SEARCH_FILTER_CATEGORIES

CATEGORIES = ("activity", "contest", "housing", "job", "youth-policy")


#: 답을 정하지 않은 질문의 답 — "말하지 않았다"에 해당하는 값들.
UNSAID = {
    "region": "none",
    "sort": "relevance",
    "date_expression": "none",
    "date_type": "available",
    "category": "지정하지 않음",
}


class Decision:
    """정해 둔 답을 돌려주는 가짜 결정 모델. 낱말은 `topics`에 든 것만 주제어라고 답한다."""

    def __init__(self, answers: dict[str, str] | None = None, topics=(), confidence=0.99):
        self.answers = answers or {}
        self.topics = topics
        self.confidence = confidence
        self.calls: list[tuple] = []

    async def decide(self, state, questions):
        self.calls.append(questions)
        return {question.name: self._answer(question) for question in questions}

    def _answer(self, question):
        if question.name == "require_eligible":
            return Verdict(self.answers.get(question.name, NO), 0.9)
        if isinstance(question, YesNo):
            topic = any(f"'{word}'" in question.instructions for word in self.topics)
            return Verdict(YES if topic else NO, 0.9 if topic else 0.1)
        value = self.answers.get(question.name, UNSAID[question.name])
        assert value in question.options, f"{question.name}에 없는 선택지: {value}"
        return Verdict(value, self.confidence)


def _interpret(judge, message="청년 월세 지원 정책 알려줘"):
    return asyncio.run(judge.interpret(SearchCommand(message), "2026-11-14"))


def test_the_enumerations_come_from_the_classifier():
    decision = Decision(
        {
            "category": "housing",
            "sort": "deadline",
            "date_type": "deadline",
            "require_eligible": "yes",
            "date_expression": "this_week",
        }
    )

    intent = _interpret(DecisionInterpreter(decision, CATEGORIES))

    assert intent.filters.category == "housing"
    assert intent.sort == "deadline"
    assert intent.date_type == "deadline"
    assert intent.require_eligible is True
    assert intent.date_expression == "this_week"
    # 모든 질문이 **한 번의 호출**로 나간다.
    assert len(decision.calls) == 1


def test_not_choosing_a_category_means_no_filter():
    """고르지 않음을 유형 이름으로 바꿔 넣으면, 모든 질문이 한 유형으로 좁혀진다."""
    decision = Decision({"category": "지정하지 않음"})

    intent = _interpret(DecisionInterpreter(decision, CATEGORIES))

    assert intent.filters.category is None


def test_without_a_category_list_the_category_is_neither_asked_nor_filtered():
    """유형을 하나로 좁히면 다른 유형에 올라온 맞는 공고를 놓친다."""
    decision = Decision()

    intent = _interpret(DecisionInterpreter(decision))

    assert intent.filters.category is None
    assert "category" not in {question.name for question in decision.calls[0]}


def test_every_searchable_category_has_a_meaning():
    """뜻이 없으면 모델이 영어 이름만 보고 고른다."""
    assert set(_CATEGORY_MEANINGS) >= SEARCH_FILTER_CATEGORIES


def test_the_region_is_a_filter_only_when_the_model_is_sure():
    """잘못 고른 지역은 맞는 공고를 통째로 뺀다."""
    sure = Decision({"region": "SEOUL"}, confidence=0.9)
    unsure = Decision({"region": "SEOUL"}, confidence=0.5)

    assert _interpret(DecisionInterpreter(sure)).filters.region == "SEOUL"
    assert _interpret(DecisionInterpreter(unsure)).filters.region is None
    assert _interpret(DecisionInterpreter(Decision())).filters.region is None


def test_only_topic_words_are_kept():
    message = "대학생이 할 수 있는 마케팅 서포터즈"

    kept = _interpret(DecisionInterpreter(Decision(topics=("마케팅", "서포터즈"))), message)
    none_left = _interpret(DecisionInterpreter(Decision()), message)

    assert kept.keywords == ["마케팅", "서포터즈"]
    # 모델이 전부 버려도 낱말을 비우지 않는다.
    assert none_left.keywords == rule_keywords(message)


def test_the_query_sentence_is_the_users_own_words():
    """이 조합은 문장을 다듬지 않는다 — 그것이 재려는 것이다."""
    decision = Decision({})

    intent = _interpret(DecisionInterpreter(decision, CATEGORIES), "월세 지원되는 공고 있어?")

    assert intent.semantic_query == "월세 지원되는 공고 있어?"


def test_keywords_are_never_empty_for_a_normal_question():
    """낱말이 비면 낱말 검색기가 **최신 목록**을 돌려준다 — 검색이 아니게 된다."""
    decision = Decision({})

    intent = _interpret(DecisionInterpreter(decision, CATEGORIES))

    assert intent.keywords, "낱말이 비었다 — 이 조합의 전제가 무너진다"


def test_a_question_made_only_of_common_words_still_yields_keywords():
    """**이 경우가 폴백의 이유다.** 흔한 말만 남은 질문에서 낱말이 비면 낱말 검색기가 조회로
    떨어져 최신 N건을 돌려준다 — 검색이 아니라 목록이 되고, 결과만 보면 드러나지 않는다.

    실제로 폴백을 없애 봤을 때 아무 시험도 깨지지 않았다: 다른 시험들이 쓰는 질문은 불용어를
    걸러도 낱말이 남는 문장이었다.
    """
    assert rule_keywords("요즘 추천 공고 좀 알려줘"), "흔한 말만 있는 질문에서 낱말이 비었다"
    assert rule_keywords("뭐 있나 알려줘"), "흔한 말만 있는 질문에서 낱말이 비었다"


def test_the_rule_strips_common_particles():
    """한국어는 조사가 붙는다 — "장학금을"이 그대로 낱말이 되면 전문 색인이 놓친다."""
    assert "장학금" in rule_keywords("대학생 장학금을 찾아줘")
    assert "월세" in rule_keywords("월세가 지원되는 정책")
    # 흔한 말은 낱말로 쓰지 않는다 — 있으면 거의 모든 공고가 걸린다.
    assert "공고" not in rule_keywords("공고 추천해줘")
    assert "추천" not in rule_keywords("공고 추천해줘")


def test_the_rule_can_be_replaced():
    """룰은 늘 불완전하다. 그래서 전략의 일부가 아니라 바꿔 끼울 수 있는 인자다."""
    decision = Decision({})
    judge = DecisionInterpreter(decision, CATEGORIES, keywords=lambda message: ["고정낱말"])

    assert _interpret(judge).keywords == ["고정낱말"]


def test_the_mixed_strategy_keeps_what_only_the_generator_can_make():
    """문장·낱말·되묻기·수치 조건은 생성 모델의 것이고, 열거형만 분류의 것이다."""

    class Generated:
        async def interpret(self, command, as_of):
            return SearchIntent(
                semantic_query="다듬은 질의",
                keywords=["월세", "청년"],
                filters=SearchFilters(category="job", region="SEOUL", min_benefit=100),
                unresolved_conditions=["소득 기준을 알 수 없다"],
                sort="relevance",
            )

    decision = Decision({"category": "housing", "sort": "benefit", "date_type": "available"})
    intent = _interpret(DecisionWithGeneratedQuery(decision, Generated(), CATEGORIES))

    assert intent.semantic_query == "다듬은 질의"
    assert intent.keywords == ["월세", "청년"]
    assert intent.unresolved_conditions == ["소득 기준을 알 수 없다"]
    assert intent.filters.region == "SEOUL" and intent.filters.min_benefit == 100
    # 열거형만 분류 모델의 답으로 바뀐다.
    assert intent.filters.category == "housing"
    assert intent.sort == "benefit"


# ---------------------------------------------------------------------------
# **어떤 질문에도 낱말이 비지 않는다**
#
# 비면 낱말 검색기가 조회로 떨어져 최신 N건을 돌려준다 — 검색이 아니라 목록이고, 결과만 보면
# 드러나지 않는다. 처음에는 불용어 폴백 하나만 두어 "뭐?"처럼 짧은 질문이 빈 목록을 냈다.
# 한 자리만 보는 시험은 폴백이 늘면 공회전하므로, 성질 자체를 여러 입력으로 고정한다.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "question",
    [
        "뭐?",
        "뭐 좀",
        "?",
        "ㅎ",
        "요즘 추천 공고 좀 알려줘",
        "경기도 장학금 알려줘",
        "2026년 청년 주거 지원",
    ],
)
def test_keywords_are_never_empty(question):
    assert rule_keywords(question), "낱말이 비면 검색이 조용히 목록으로 바뀐다"


def test_a_blank_question_has_no_keywords():
    """빈 질문은 **입구에서 거절된다**(`AISearchRequest.nonblank`) — 여기 오지 않는다.

    그 사실을 적어 두는 이유: 위 성질이 "무슨 입력에든 무언가를 만들어낸다"로 읽히면, 빈
    질문에 공백 한 칸을 낱말로 넣는 구현도 맞는 것이 된다.
    """
    assert rule_keywords("   ") == []


def test_when_topics_overflow_the_likeliest_stay_in_the_order_they_were_said():
    words = [f"낱말{n}" for n in range(_MAX_TOPICS + 2)]
    verdicts = [Verdict(YES, 0.6), Verdict(YES, 0.55), *[Verdict(YES, 0.9)] * _MAX_TOPICS]
    assert _topics(words, verdicts) == words[2:]
    assert _topics(words, [Verdict(NO, 0.1)] * len(words)) == []
