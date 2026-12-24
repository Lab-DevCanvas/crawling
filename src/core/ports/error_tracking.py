"""예상하지 못한 오류를 추적 서비스에 남기는 계약.

알림(`src/core/ports/alerting.py`)과 나눈 이유: 알림은 "지금 봐야 한다"를 사람에게 전하고, 이쪽은
같은 오류를 묶어 횟수와 처음 나타난 시점을 보여 준다. 알림은 사건마다 한 통이라 그 질문에 답하지
못한다. 둘은 추적 식별자와 사건 주소로 이어진다.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Protocol

from src.shared.observability.trail import Step


@dataclass(frozen=True)
class TrackedError:
    """추적 서비스가 받아 둔 사건 하나."""

    event_id: str
    #: 그 사건을 바로 여는 주소. 주소를 만들 값이 설정에 없으면 비어 있다.
    url: str = ""


class ErrorTrackerPort(Protocol):
    """오류를 남긴다."""

    def capture(
        self,
        exc: BaseException,
        *,
        trace_id: str,
        tags: Mapping[str, str],
        trail: Iterable[Step] = (),
        details: Mapping[str, Mapping[str, object]] | None = None,
    ) -> TrackedError | None:
        """오류 하나를 남긴다. 남기지 않았으면 `None`이다. **예외를 올리지 않는다.**

        `tags`에는 우리가 정한 값(경로 틀, 메서드, 회차 이름)만 넣는다. 사용자가 보낸 값은 넣지
        않는다. `trail`은 오류 전에 지나온 걸음, `details`는 이름 붙은 묶음(요청·오류의 세부)이다.
        글은 구현이 가려서 내보낸다.
        """
        ...

    def close(self) -> None:
        """남은 것을 정해진 시간 안에서만 보내고 끝낸다."""
        ...
