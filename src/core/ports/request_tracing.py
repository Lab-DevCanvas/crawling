"""요청 하나가 **얼마나 걸렸는지**를 성능 추적 서비스에 남기는 계약.

오류 추적(`src/core/ports/error_tracking.py`)과 나눈 이유: 오류는 사건마다 하나씩 남지만, 이쪽은
**성공한 요청까지** 표본으로 남겨 느려지는 경로를 찾는다. 같은 계약에 두면 "오류만 보내는 구현"이
이 일을 할 수 없다는 사실이 타입에 드러나지 않는다.

남기는 것은 우리가 정한 값뿐이다 — 경로 **틀**, 메서드, 상태 코드, 걸린 시간, 추적 식별자. 실제 경로·
질의 문자열·본문은 남기지 않는다(실제 경로에는 식별자가, 질의에는 검색어가 들어 있다).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Protocol

from src.shared.observability.trail import Step


class RequestTracerPort(Protocol):
    """요청의 걸린 시간을 남긴다."""

    def record_request(
        self,
        *,
        route: str,
        method: str,
        status: int,
        started_at: float,
        finished_at: float,
        trace_id: str,
        tags: Mapping[str, str],
        trail: Iterable[Step] = (),
    ) -> bool:
        """요청 하나를 남긴다. 표본에 들어 실제로 남겼으면 참. **예외를 올리지 않는다.**

        `started_at`·`finished_at`은 유닉스 시각(초)이다. 표본을 고르는 일은 구현이 한다 — 부르는
        쪽이 고르면 비율을 바꾸려고 호출하는 자리를 전부 고쳐야 한다. `trail`의 걸음 가운데 시간이 있는
        것(저장소·바깥 호출)은 요청 안의 구간이 된다.
        """
        ...
