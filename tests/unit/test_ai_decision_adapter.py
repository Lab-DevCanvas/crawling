"""결정 모델 어댑터가 **보내는 요청과 받는 답을 다루는 방식**.

응답의 모양은 실제 호출에서 받은 것을 옮겼다. 여기서 고정하는 것은 품질이 아니라 **계약**이다 —
무엇을 보내고, 무엇을 받아들이지 않는가.
"""

import asyncio

import pytest

from src.core.ports.decision import NO, YES, Choice, YesNo
from src.infra.ai_decision import DecisionModel
from src.shared.errors.ai_search import AIProviderError

QUESTIONS = (
    Choice(name="candidate_0", instructions="판단한다", options=("적합", "부적합")),
    Choice(name="candidate_1", instructions="판단한다", options=("적합", "부적합")),
)


def _model() -> DecisionModel:
    return DecisionModel("key", "jev-latest", 5.0, base_url="https://decision.example/v1")


def _answer(monkeypatch, body):
    sent = {}

    async def post_json(url, payload, *, headers, timeout, provider):
        sent["url"], sent["payload"], sent["headers"] = url, payload, headers
        return body

    monkeypatch.setattr("src.infra.ai_decision.post_json", post_json)
    return sent


def test_the_request_carries_every_question_in_one_body(monkeypatch):
    """질문을 묶어 보내는 것이 이 모델을 쓰는 이유다."""
    sent = _answer(
        monkeypatch,
        {"answers": {"candidate_0": {"choice": "적합"}, "candidate_1": {"choice": "부적합"}}},
    )

    verdicts = asyncio.run(_model().decide("상태", QUESTIONS))

    assert sent["url"] == "https://decision.example/v1/systemone"
    assert set(sent["payload"]["questions"]) == {"candidate_0", "candidate_1"}
    assert sent["payload"]["questions"]["candidate_0"]["criteria"] == {
        "적합": "적합",
        "부적합": "부적합",
    }
    assert sent["headers"]["Authorization"] == "Bearer key"
    assert verdicts["candidate_0"].value == "적합"


def test_the_confidence_is_carried_but_never_required(monkeypatch):
    """고르는 질문의 확신은 덤이다 — 없다고 판정이 실패하지 않는다."""
    _answer(
        monkeypatch,
        {
            "answers": {
                "candidate_0": {"choice": "적합", "confidence": 0.87},
                "candidate_1": {"choice": "부적합"},
            }
        },
    )

    verdicts = asyncio.run(_model().decide("상태", QUESTIONS))

    assert verdicts["candidate_0"].confidence == pytest.approx(0.87)
    assert verdicts["candidate_1"].confidence is None


@pytest.mark.parametrize(
    "body",
    [
        {"answers": {"candidate_0": {"choice": "적합"}}},  # 질문 하나에 답하지 않았다
        {"answers": {"candidate_0": {"choice": "그럴듯함"}, "candidate_1": {"choice": "적합"}}},
        {"answers": "표가 아니다"},
        {},
    ],
)
def test_an_answer_outside_the_contract_is_refused(monkeypatch, body):
    """서버가 추측해 메우면 **그 추측이 판정 결과**가 된다."""
    _answer(monkeypatch, body)

    with pytest.raises(AIProviderError):
        asyncio.run(_model().decide("상태", QUESTIONS))


def test_the_meaning_of_an_option_is_sent_with_it(monkeypatch):
    sent = _answer(monkeypatch, {"answers": {"kind": {"choice": "a", "confidence": 1.0}}})
    question = Choice("kind", "고른다", ("a", "b"), {"a": "첫째"})

    asyncio.run(_model().decide({"질문": "월세"}, (question,)))

    assert sent["payload"]["state"] == {"질문": "월세"}
    assert sent["payload"]["questions"]["kind"]["criteria"] == {"a": "첫째", "b": "b"}


def test_a_yes_no_question_is_answered_with_a_likelihood(monkeypatch):
    sent = _answer(monkeypatch, {"answers": {"p0": {"noul": 0.92}, "p1": {"noul": 0.03}}})
    questions = (YesNo("p0", "맞는가?", "맞다", "아니다"), YesNo("p1", "맞는가?"))

    verdicts = asyncio.run(_model().decide("상태", questions))

    assert sent["payload"]["questions"] == {
        "p0": {
            "type": "noul",
            "instructions": "맞는가?",
            "criteria": {"true": "맞다", "false": "아니다"},
        },
        "p1": {"type": "noul", "instructions": "맞는가?"},
    }
    assert (verdicts["p0"].value, verdicts["p0"].confidence) == (YES, pytest.approx(0.92))
    assert (verdicts["p1"].value, verdicts["p1"].confidence) == (NO, pytest.approx(0.03))


@pytest.mark.parametrize("noul", [None, "0.9", True, -0.1, 1.2, float("nan")])
def test_a_likelihood_outside_zero_to_one_is_refused(monkeypatch, noul):
    """순서를 세우는 값이라 엉뚱한 수 하나가 그 공고를 맨 앞이나 맨 뒤로 보낸다."""
    _answer(monkeypatch, {"answers": {"p0": {"noul": noul}}})

    with pytest.raises(AIProviderError):
        asyncio.run(_model().decide("상태", (YesNo("p0", "맞는가?"),)))


def test_a_missing_key_fails_loudly_instead_of_returning_nothing():
    """빈 답을 돌려주면 "아무것도 고르지 않았다"와 구별되지 않는다."""
    model = DecisionModel("", "jev-latest", 5.0, base_url="https://decision.example/v1")

    with pytest.raises(AIProviderError):
        asyncio.run(model.decide("상태", QUESTIONS))


def test_asking_nothing_is_a_programming_error():
    with pytest.raises(ValueError):
        asyncio.run(_model().decide("상태", ()))
