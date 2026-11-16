"""같은 일로 **도배하지 않는다** — 무엇을 묶고, 몇 건이 묶였는지 세는 규칙.

## 왜 묶는가

서버 오류는 혼자 오지 않는다. 의존 하나가 죽으면 같은 예외가 초당 수십 번 난다. 그것을 그대로
보내면 받는 쪽이 요청을 거절하기 시작하고(레이트리밋), **그때 들어온 다른 종류의 알림이 함께
버려진다** — 가장 알아야 할 순간에 알림이 사라진다.

## 왜 종류별로 묶는가

전체 건수만 제한하면 한 종류가 그 몫을 다 차지하고 **다른 종류가 가려진다.** 종류별로 창을
따로 두면, 쏟아지는 한 종류와 처음 보는 한 건이 서로를 가리지 않는다.

## 묶인 건수를 함께 돌려주는 이유

"다섯 번 났다"와 "오백 번 났다"는 다른 상황이고, 창 안에서 조용히 버리면 그 차이가 사라진다.
그래서 창이 끝난 뒤 보내는 알림에 **그 사이 몇 번 났는지**를 함께 적을 수 있도록, 묶인 수를
값으로 돌려준다.

## 왜 프로세스 안의 기억인가

이 판단은 "방금 보냈는가"뿐이고, 그 기억이 사라지면 **한 번 더 보내는 것**이 최악이다. 공유
저장소를 두면 알림을 보내려고 저장소에 의존하게 되고, 그 저장소가 죽은 상황이 바로 알림이
필요한 순간이다. 재기동하면 한 건이 더 갈 수 있다 — 그쪽이 안 가는 것보다 낫다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta


@dataclass(frozen=True)
class AlertDecision:
    """보낼지 말지와, 묶여 있던 건수."""

    should_send: bool
    #: 이번 건을 포함해 그 창에서 발생한 횟수. 보낼 때만 의미가 있다.
    occurrences: int


@dataclass
class AlertThrottle:
    """종류마다 `window` 동안 한 번만 통과시킨다."""

    window: timedelta
    #: 종류 → (그 종류를 마지막으로 보낸 시각, 그 뒤 쌓인 건수)
    _state: dict[str, tuple[datetime, int]] = field(default_factory=dict)
    #: 기억하는 종류 수의 상한. 종류가 입력에 따라 늘어날 수 있으면 이 표가 계속 자란다 —
    #: 알림 때문에 메모리를 먹는 일은 없어야 한다. 넘치면 가장 오래된 것을 버린다(그 종류는
    #: 다음에 한 번 더 갈 수 있고, 그쪽이 안 가는 것보다 낫다).
    capacity: int = 256

    def decide(self, kind: str, now: datetime) -> AlertDecision:
        """`kind`를 지금 보낼지 판단하고, 묶인 건수를 함께 돌려준다."""
        last = self._state.get(kind)
        if last is None or now - last[0] >= self.window:
            pending = 0 if last is None else last[1]
            self._state[kind] = (now, 0)
            self._forget_oldest()
            return AlertDecision(should_send=True, occurrences=pending + 1)
        self._state[kind] = (last[0], last[1] + 1)
        return AlertDecision(should_send=False, occurrences=last[1] + 1)

    def _forget_oldest(self) -> None:
        while len(self._state) > self.capacity:
            oldest = min(self._state, key=lambda kind: self._state[kind][0])
            del self._state[oldest]
