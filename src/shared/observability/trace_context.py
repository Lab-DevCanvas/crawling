"""지금 다루고 있는 사건의 식별자를 **들고 다니는** 자리.

## 왜 전역이 아니라 맥락 변수인가

서버는 요청 여럿을 겹쳐 다룬다. 전역 변수에 넣으면 나중 요청이 앞 요청의 값을 덮어, 로그 한
줄에 **다른 요청의 식별자**가 찍힌다. 그 로그는 틀렸다는 사실조차 드러내지 않으므로, 그것으로
좇은 사람은 엉뚱한 요청을 들여다본다.

맥락 변수(`contextvars`)는 그 흐름에서만 보이고 비동기 호출을 따라 넘어간다. 그래서 로그를
남기는 자리는 식별자를 **인자로 받지 않아도** 된다 — 받게 하면 로그를 남기는 모든 함수의
서명에 그 인자가 붙고, 빠뜨린 자리는 조용히 식별자 없는 줄을 남긴다.

## 왜 여기에 환경변수 읽기가 없는가

배치 진입점은 환경에서 식별자를 물려받는다. 그 읽기는 **설정의 단일 진입점**이 한다
(`src/shared/config/settings.py`의 `trace_id`) — 환경변수 이름이 두 곳에 생기면 한쪽만
고쳐지고, 그러면 값이 조용히 빈다.
"""

from __future__ import annotations

from contextvars import ContextVar

#: 값이 없을 때 적는 글자. **비워 두지 않는다** — 빈 자리는 "식별자가 없는 사건"과 "읽지
#: 못했다"를 가르지 못한다. 보내는 쪽의 같은 뜻을 가진 값과 글자를 맞춘다.
UNKNOWN_TRACE_ID = "no-trace"

_TRACE_ID: ContextVar[str] = ContextVar("taco_trace_id", default=UNKNOWN_TRACE_ID)


def set_trace_id(value: str) -> None:
    """이 흐름의 식별자를 정한다. 빈 값은 `UNKNOWN_TRACE_ID`로 둔다."""
    _TRACE_ID.set(value.strip() or UNKNOWN_TRACE_ID)


def current_trace_id() -> str:
    """이 흐름의 식별자."""
    return _TRACE_ID.get()
