"""결정 모델 어댑터가 **보내는 요청과 받는 답을 다루는 방식**.

이 공급자에 실제로 붙여 본 적이 없다(키가 아직 없다). 그래서 여기서 고정하는 것은 품질이
아니라 **계약**이다 — 무엇을 보내고, 무엇을 받아들이지 않는가. 붙인 뒤 응답 모양이 다르면 이
시험이 먼저 깨지고, 그것이 "검색이 조용히 이상해지는" 것보다 낫다.
"""

import asyncio

import pytest

from src.core.ports.decision import Choice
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
        {"questions": {"candidate_0": {"value": "적합"}, "candidate_1": {"value": "부적합"}}},
    )

    verdicts = asyncio.run(_model().decide("상태", QUESTIONS))

    assert sent["url"] == "https://decision.example/v1/systemone"
    assert set(sent["payload"]["questions"]) == {"candidate_0", "candidate_1"}
    assert sent["payload"]["questions"]["candidate_0"]["criteria"] == ["적합", "부적합"]
    assert sent["headers"]["Authorization"] == "Bearer key"
    assert verdicts["candidate_0"].value == "적합"


def test_the_confidence_is_carried_but_never_required(monkeypatch):
    """확신은 기록용이다 — 없다고 판정이 실패하지 않고, 있다고 분기하지도 않는다."""
    _answer(
        monkeypatch,
        {
            "questions": {
                "candidate_0": {"value": "적합", "confidence": 0.87},
                "candidate_1": {"value": "부적합"},
            }
        },
    )

    verdicts = asyncio.run(_model().decide("상태", QUESTIONS))

    assert verdicts["candidate_0"].confidence == pytest.approx(0.87)
    assert verdicts["candidate_1"].confidence is None


@pytest.mark.parametrize(
    "body",
    [
        {"questions": {"candidate_0": {"value": "적합"}}},  # 질문 하나에 답하지 않았다
        {"questions": {"candidate_0": {"value": "그럴듯함"}, "candidate_1": {"value": "적합"}}},
        {"questions": "표가 아니다"},
    ],
)
def test_an_answer_outside_the_contract_is_refused(monkeypatch, body):
    """서버가 추측해 메우면 **그 추측이 판정 결과**가 된다."""
    _answer(monkeypatch, body)

    with pytest.raises(AIProviderError):
        asyncio.run(_model().decide("상태", QUESTIONS))


def test_a_missing_key_fails_loudly_instead_of_returning_nothing():
    """빈 답을 돌려주면 "아무것도 고르지 않았다"와 구별되지 않는다."""
    model = DecisionModel("", "jev-latest", 5.0, base_url="https://decision.example/v1")

    with pytest.raises(AIProviderError):
        asyncio.run(model.decide("상태", QUESTIONS))


def test_asking_nothing_is_a_programming_error():
    with pytest.raises(ValueError):
        asyncio.run(_model().decide("상태", ()))
