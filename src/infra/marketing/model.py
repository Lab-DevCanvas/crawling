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
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any, Final

#: 마케팅 글은 짧다. 같은 급의 빠른 모델을 앞에서부터 쓴다. 하나가 과부하이거나 제공이 끝나도
#: 다음 모델이 답하면 글의 품질이 유지된다.
MODELS: Final = ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite")
ENDPOINT: Final = "https://generativelanguage.googleapis.com/v1beta/models"
TIMEOUT_SECONDS: Final = 30
#: 잠시 뒤에 다시 부르면 풀리는 응답. 그 밖의 거절(없는 모델·틀린 키)은 다시 불러도 같다.
TRANSIENT: Final = frozenset({429, 500, 502, 503, 504})
#: 다시 부르기 전에 기다리는 초. 길이가 곧 재시도 횟수다.
RETRY_DELAYS: Final = (2.0, 8.0, 20.0)
#: 다음 모델로 넘어가도 되는 거절. 없는 모델(404)은 일시적이지 않지만 다른 모델은 답할 수 있다.
#: 틀린 키(401·403)나 잘못된 요청(400)은 모델을 바꿔도 같으므로 바로 올린다.
NEXT_MODEL: Final = TRANSIENT | {404}


def _send(request: urllib.request.Request) -> Any:
    """한 번 보내고, 일시적인 거절이면 간격을 늘려 다시 보낸다. 끝까지 안 되면 그대로 올린다."""
    for delay in (*RETRY_DELAYS, None):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            if delay is None or error.code not in TRANSIENT:
                raise
        except (urllib.error.URLError, TimeoutError):
            if delay is None:
                raise
        time.sleep(delay)
    raise AssertionError("도달하지 않는다")  # pragma: no cover


def _ask_in_order(requests: list[urllib.request.Request]) -> Any:
    """앞 모델부터 묻고, 다른 모델이 답할 수 있는 실패면 다음 모델에 묻는다. 모두 실패하면
    마지막 실패를 올린다."""
    for request in requests[:-1]:
        try:
            return _send(request)
        except urllib.error.HTTPError as error:
            if error.code not in NEXT_MODEL:
                raise
        except (urllib.error.URLError, TimeoutError):
            pass
    return _send(requests[-1])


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
        # 열쇠를 **머리말로** 보낸다. 질의 문자열에 실으면 그 주소가 예외 메시지와 역추적에
        # 그대로 들어오고, 그 역추적은 자동 수정이 모델에게 보내는 글이 된다 — 열쇠가
        # 제공자에게 평문으로 가는 길이 된다.
        answered = _ask_in_order(
            [
                urllib.request.Request(
                    f"{ENDPOINT}/{model}:generateContent",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "x-goog-api-key": api_key,
                    },
                    method="POST",
                )
                for model in MODELS
            ]
        )
        candidates = answered.get("candidates") or []
        if not candidates:
            return ""
        # **끊긴 답은 쓰지 않는다.** 상한에 걸려 끊기면 문장이 중간에서 멈추고, 그 반 문장이
        # 그대로 바깥 플랫폼에 올라간다 — 되돌릴 수 없다. 빈 글자를 돌려주면 부르는 쪽이
        # 사람이 쓴 요약으로 되돌아간다.
        if candidates[0].get("finishReason") not in (None, "STOP"):
            return ""
        parts = (candidates[0].get("content") or {}).get("parts") or []
        return "".join(str(part.get("text", "")) for part in parts).strip()

    return ask
