"""분류·결정 전용 공급자 어댑터 — 글을 쓰지 않고 선택지와 확률만 답하는 모델.

필요 환경변수: `DECISION_API_KEY`(인증), `DECISION_BASE_URL`·`DECISION_MODEL`(주소와 모델 이름,
기본값은 설정이 갖는다).

## 요청의 모양

상태 하나(판단 대상)와 **이름 붙인 질문들**을 함께 보낸다. 후보 열 건의 판정이 호출 한 번이
되는 것이 이 모델을 쓰는 이유이므로, 이 어댑터는 한 건씩 보내는 길을 두지 않는다.

## 답을 믿지 않는 자리

- 질문 이름이 빠졌거나 **선택지 밖의 값**이 오면 거절한다. 서버가 추측해 메우면 그 추측이
  판정 결과가 된다.
- 확률은 담아서 올리되 **분기에 쓰지 않는다**(이유는 Port의 docstring).
"""

from __future__ import annotations

from typing import Any

from src.core.ports.decision import Choice, Verdict
from src.infra.ai_endpoints import post_json
from src.shared.errors.ai_search import AIProviderError


class DecisionModel:
    """결정 모델 HTTP 어댑터."""

    def __init__(self, api_key: str, model: str, timeout: float, *, base_url: str):
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.base_url = base_url.rstrip("/")

    async def decide(self, state: str, questions: tuple[Choice, ...]) -> dict[str, Verdict]:
        if not self.api_key:
            # 키가 없는데 호출까지 오면 조립이 거절하지 못한 것이다 — 조용히 빈 답을 돌려주면
            # "판정이 아무것도 고르지 않았다"와 구별되지 않는다.
            raise AIProviderError("결정 모델 설정이 올바르지 않습니다.")
        if not questions:
            raise ValueError("질문이 없는 결정 요청")
        payload: dict[str, Any] = {
            "model": self.model,
            "state": state,
            "questions": {
                question.name: {
                    "type": "choice",
                    "instructions": question.instructions,
                    "criteria": list(question.options),
                }
                for question in questions
            },
        }
        body = await post_json(
            f"{self.base_url}/systemone",
            payload,
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=self.timeout,
            provider="decision",
        )
        return self._verdicts(body, questions)

    def _verdicts(self, body: dict[str, Any], questions: tuple[Choice, ...]) -> dict[str, Verdict]:
        answers = body.get("questions") if isinstance(body.get("questions"), dict) else body
        if not isinstance(answers, dict):
            raise AIProviderError("결정 모델 응답을 해석할 수 없습니다.")
        verdicts: dict[str, Verdict] = {}
        for question in questions:
            answer = answers.get(question.name)
            if not isinstance(answer, dict):
                raise AIProviderError("결정 모델이 답하지 않은 질문이 있습니다.")
            value = answer.get("value")
            if not isinstance(value, str) or value not in question.options:
                raise AIProviderError("결정 모델이 선택지 밖의 값을 돌려주었습니다.")
            confidence = answer.get("confidence")
            verdicts[question.name] = Verdict(
                value=value,
                confidence=float(confidence) if isinstance(confidence, int | float) else None,
            )
        return verdicts
