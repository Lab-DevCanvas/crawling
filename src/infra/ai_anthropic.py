"""Anthropic 어댑터 — 능력 Port를 공급자 SDK로 만족시킨다.

역할/범위: `src/` 안에서 `anthropic` SDK를 import하는 **유일한 곳**이다(테스트는 이 어댑터를
검증하려고 SDK 타입을 쓴다). 도메인은 Port만 알고,
여기서 그 Port를 공급자의 어휘(도구 강제, tool_use 블록)로 옮긴다.

스키마 강제 방식: 이름 붙인 도구 호출을 강제하므로 응답은 항상 주어진 스키마를 따르는 구조다.
공급자가 스키마를 검증해 만들어 주므로 여기서 JSON을 따로 파싱하지 않는다 — 그 강제 자체가
방어의 한 축이다(`src/core/services/refinement/structured_extractor.py` 참고).

지시문과 입력 문장은 받은 그대로 보낸다. 거기에 인젝션 방어가 들어 있고, 공급자 구현이 손대면
그 방어가 공급자마다 달라진다.
"""

from __future__ import annotations

from typing import Any

import anthropic
from anthropic.types import ToolUseBlock

from src.shared.errors.refinement import RefinementAIError


class AnthropicSchemaGuidedText:
    """능력 Port 구현.

    키와 모델은 받는다 — 여기서 설정을 읽지 않는다. 구현이 설정을 직접 읽으면 조립 지점이
    흐려지고, 테스트가 환경에 따라 다르게 돌아간다.
    """

    def __init__(
        self, api_key: str, model: str, *, client: anthropic.Anthropic | None = None
    ) -> None:
        self._client = client or anthropic.Anthropic(api_key=api_key)
        self._model = model

    def complete(
        self,
        *,
        task_name: str,
        task_instructions: str,
        system: str,
        user: str,
        output_schema: dict[str, Any],
        max_output_tokens: int,
    ) -> dict[str, Any]:
        try:
            response = self._client.messages.create(
                model=self._model,
                max_tokens=max_output_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                tools=[
                    {
                        "name": task_name,
                        # 도구 설명에는 작업 지시만 싣는다 — 방어 문구는 system에만 들어간다.
                        "description": task_instructions,
                        "input_schema": output_schema,
                    }
                ],
                tool_choice={"type": "tool", "name": task_name},
            )
        except anthropic.APIError as cause:
            raise RefinementAIError(f"Claude API 호출 실패: {cause}") from cause

        blocks = [block for block in response.content if isinstance(block, ToolUseBlock)]
        if not blocks:
            raise RefinementAIError(
                f"Claude 응답에 tool_use 블록이 없음(stop_reason={response.stop_reason}) — "
                "도구 호출을 강제했는데도 없다는 건 예상 밖 응답이므로 이 항목은 "
                "REVIEW_REQUIRED로 처리해야 한다."
            )

        data = blocks[0].input
        # SDK가 이 값을 매핑으로 검증하므로 실제로는 객체가 아닐 수 없다. 그래도 가드를 두는
        # 이유는 SDK 타입이 이것을 `object`로 선언해 타입 검사가 좁히기를 요구하기 때문이다 —
        # 실제 타입으로는 도달할 수 없어 테스트로 덮지 않는다.
        if not isinstance(data, dict):
            raise RefinementAIError("Claude 응답의 tool_use 입력이 객체가 아니다.")
        return data
