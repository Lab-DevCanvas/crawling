"""마케팅 글을 쓰는 모델을 부르는 자리.

역할/범위: 키를 받아 "글을 주면 글을 돌려주는" 함수 하나를 만든다. 도메인은 그 함수만 보고
어느 공급자인지 모른다.

## 왜 검색이 쓰는 호출부를 같이 쓰지 않나

키가 다르다. 마케팅은 **전용 키**를 쓰고(`MARKETING_GOOGLE_AI_API_KEY`), 그래야 무료 한도가
검색과 나뉜다. 같이 쓰면 한도가 함께 깎이고, 어느 쪽이 깎았는지 알 수 없다 — 그러면 검색이
느려진 날 원인을 마케팅에서 찾을 수가 없다.

## 왜 실패를 삼키지 않나

부르는 쪽이 모델 없이도 돌 수 있게 짜여 있다(원문 요약을 그대로 쓴다). 여기서 삼키면 그
대비가 동작하지 않고, 빈 글이 그대로 올라간다.
"""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Callable
from typing import Any, Final

#: 마케팅 글은 짧다. 같은 급의 빠른 모델을 쓴다.
MODEL: Final = "gemini-2.5-flash"
ENDPOINT: Final = "https://generativelanguage.googleapis.com/v1beta/models"
TIMEOUT_SECONDS: Final = 30


def gemini_caller(api_key: str) -> Callable[[str], str]:
    """글을 주면 글을 돌려주는 함수. 키가 비어 있으면 만들지 않는다."""
    if not api_key:
        raise ValueError("마케팅 전용 모델 키가 비어 있다")

    def ask(prompt: str) -> str:
        payload: dict[str, Any] = {
            "contents": [{"parts": [{"text": prompt}]}],
            # 마케팅 문구는 매번 조금씩 달라도 되지만, 사실을 지어내면 안 된다. 낮게 둔다.
            "generationConfig": {"temperature": 0.4, "maxOutputTokens": 512},
        }
        request = urllib.request.Request(
            f"{ENDPOINT}/{MODEL}:generateContent?key={api_key}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
            answered = json.loads(response.read().decode("utf-8"))
        candidates = answered.get("candidates") or []
        if not candidates:
            return ""
        parts = (candidates[0].get("content") or {}).get("parts") or []
        return "".join(str(part.get("text", "")) for part in parts).strip()

    return ask
