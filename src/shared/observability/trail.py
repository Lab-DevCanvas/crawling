"""요청 하나가 **지나온 길** — 오류가 나기 전에 무엇을 불렀고 얼마나 걸렸는가.

역추적은 터진 순간의 호출 경로만 말한다. "그 전에 어느 저장소를 몇 번 불렀고 무엇이 느렸는가"는 거기에
없고, 원인은 자주 그쪽에 있다. 그래서 요청마다 걸음을 모아 두었다가 오류 추적과 시간 추적이 함께 쓴다.

걸음을 남기는 자리는 셋이다: 우리 로그(아래 `TrailHandler`), 저장소 드라이버(`src/infra/db.py`,
`src/infra/postgres/engine.py`), 바깥 모델 호출(`src/infra/ai_endpoints.py`). 부르는 코드는 걸음을
모른다 — 새 기능이 저장소를 부르면 저절로 남는다.

**값은 남기지 않는다.** 저장소 걸음에는 명령·모음 이름·걸린 시간만 적는다. 로그 걸음은 사람이 쓴 글을
담을 수 있으므로 나갈 때 가린다(`src/infra/error_tracking_sentry.py`).
"""

from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Final

#: 한 요청이 들고 있는 걸음의 상한. 넘치면 **오래된 것부터** 버린다 — 오류에 가까운 쪽이 값지다.
MAX_STEPS: Final = 100

#: 걸음으로 남기는 로거의 뿌리 이름.
OUR_LOGGERS: Final = "taco_infocroll"


@dataclass(frozen=True)
class Step:
    """걸음 하나."""

    #: 어떤 일이었나: `log`, `db`, `http`.
    kind: str
    message: str
    #: 시작한 유닉스 시각(초).
    at: float
    duration_ms: float = 0.0
    level: str = "info"
    data: Mapping[str, str | int | float] = field(default_factory=dict)


Trail = deque[Step]

_CURRENT: ContextVar[Trail | None] = ContextVar("taco_trail", default=None)


def begin() -> Trail:
    """이 흐름의 걸음을 새로 모으기 시작한다. 돌려준 것을 요청이 들고 있는다.

    맥락 변수에만 두지 않는 이유: 가장 바깥의 오류 핸들러는 요청의 맥락 밖에서 돈다.
    """
    trail: Trail = deque(maxlen=MAX_STEPS)
    _CURRENT.set(trail)
    return trail


def add(step: Step) -> None:
    """걸음 하나를 남긴다. 모으는 중이 아니면(배치·시험) 아무것도 하지 않는다."""
    if (trail := _CURRENT.get()) is not None:
        trail.append(step)


@contextmanager
def timed(kind: str, message: str) -> Iterator[None]:
    """이 구간의 걸린 시간을 걸음으로 남긴다. 터져도 남긴다."""
    started, clock, level = time.time(), time.perf_counter(), "info"
    try:
        yield
    except BaseException:
        level = "error"
        raise
    finally:
        add(Step(kind, message, started, (time.perf_counter() - clock) * 1000, level))


class TrailHandler(logging.Handler):
    """우리 로그 한 줄을 걸음으로도 남긴다."""

    def emit(self, record: logging.LogRecord) -> None:
        if not record.name.startswith(OUR_LOGGERS):
            return
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - 형식이 틀린 로그가 요청을 깨뜨리지 않는다
            message = str(record.msg)
        add(
            Step("log", message, record.created, 0.0, record.levelname.lower(), {"by": record.name})
        )
