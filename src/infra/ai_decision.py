"""분류·결정 전용 공급자 어댑터 — 글을 쓰지 않고 선택지와 확률만 답하는 모델.

필요 환경변수: `DECISION_API_KEY`(인증), `DECISION_BASE_URL`·`DECISION_MODEL`(주소와 모델 이름,
기본값은 설정이 갖는다).

## 요청의 모양

상태 하나(판단 대상)와 **이름 붙인 질문들**을 함께 보낸다. 후보 열 건의 판정이 호출 한 번이
되는 것이 이 모델을 쓰는 이유이므로, 이 어댑터는 한 건씩 보내는 길을 두지 않는다.

질문은 두 종류다. `choice`의 `criteria`는 **선택지 이름에서 뜻으로 가는 표**이고(목록을 보내면
422로 거절된다), `noul`은 "예"의 확률 하나를 답한다. 답은 `answers` 아래에 질문 이름으로 온다.

## 답을 믿지 않는 자리

질문 이름이 빠졌거나 **선택지 밖의 값**, 0과 1 사이가 아닌 확률이 오면 거절한다. 서버가 추측해
메우면 그 추측이 판정 결과가 된다.
"""

from __future__ import annotations

from typing import Any

from src.core.ports.decision import NO, YES, Choice, Question, Verdict
from src.infra.ai_endpoints import post_json
from src.shared.errors.ai_search import AIProviderError


class DecisionModel:
    """결정 모델 HTTP 어댑터."""

    def __init__(self, api_key: str, model: str, timeout: float, *, base_url: str):
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.base_url = base_url.rstrip("/")

    async def decide(
        self, state: str | dict, questions: tuple[Question, ...]
    ) -> dict[str, Verdict]:
        if not self.api_key:
            # 키가 없는데 호출까지 오면 조립이 거절하지 못한 것이다 — 조용히 빈 답을 돌려주면
            # "판정이 아무것도 고르지 않았다"와 구별되지 않는다.
            raise AIProviderError("결정 모델 설정이 올바르지 않습니다.")
        if not questions:
            raise ValueError("질문이 없는 결정 요청")
        body = await post_json(
            f"{self.base_url}/systemone",
            {
                "model": self.model,
                "state": state,
                "questions": {question.name: _asked(question) for question in questions},
            },
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=self.timeout,
            provider="decision",
        )
        answers = body.get("answers")
        if not isinstance(answers, dict):
            raise AIProviderError("결정 모델 응답을 해석할 수 없습니다.")
        return {
            question.name: _verdict(question, answers.get(question.name)) for question in questions
        }


def _asked(question: Question) -> dict[str, Any]:
    """질문 하나를 공급자의 모양으로 바꾼다."""
    if isinstance(question, Choice):
        meanings = question.meanings
        return {
            "type": "choice",
            "instructions": question.instructions,
            "criteria": {option: meanings.get(option, option) for option in question.options},
        }
    asked: dict[str, Any] = {"type": "noul", "instructions": question.instructions}
    if question.yes and question.no:
        asked["criteria"] = {"true": question.yes, "false": question.no}
    return asked


def _verdict(question: Question, answer: Any) -> Verdict:
    """답 하나를 확인하고 옮긴다."""
    if not isinstance(answer, dict):
        raise AIProviderError("결정 모델이 답하지 않은 질문이 있습니다.")
    if isinstance(question, Choice):
        value = answer.get("choice")
        if value not in question.options:
            raise AIProviderError("결정 모델이 선택지 밖의 값을 돌려주었습니다.")
        return Verdict(value, _probability(answer.get("confidence")))
    likely = _probability(answer.get("noul"))
    if likely is None:
        raise AIProviderError("결정 모델이 확률이 아닌 값을 돌려주었습니다.")
    return Verdict(YES if likely >= 0.5 else NO, likely)


def _probability(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 1:
        return None
    return float(value)
