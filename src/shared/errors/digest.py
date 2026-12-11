"""하루에 한 번만 말하기 — 등급 낮춘 알림을 묶는 자리.

## 왜 묶는가

커넥션이 죽는 것은 손쓸 일이 없는 고장이고(`src/shared/errors/storage.py`), 그래서 등급을
`WARNING`으로 내렸다. 그런데 **등급이 낮아도 올 때마다 오면 채널은 똑같이 시끄럽다.** 풀러가
설정을 다시 읽는 순간에는 여러 요청이 동시에 끊기므로, 한 사건이 알림 여러 개가 된다.

운영자 결정(2026-12-10): 이런 것은 **하루 요약**으로 묶는다. 개별로는 조용하고, 하루에 한 번
"어제 연결 끊김 n번"으로 간다.

## 왜 메모리에 모으는가

이 셈이 필요한 곳은 API 프로세스이고, 사고 이력이 사는 파일은 **다른 기계**에 있다
(`scripts/orchestration/incidents.py` — 오케스트레이터 기계). API가 거기에 쓸 수 없다.

그래서 대가를 받아들인다: **프로세스가 다시 뜨면 그날 모은 셈이 사라진다.** 사건 자체는
구조화 로그에 추적 글자와 함께 남으므로 없어지지 않고, 다른 방법은 새 저장소를 들이는 것이어서
예산과 단순함 양쪽에 어긋난다. 이 한계를 아는 것이 숨기는 것보다 낫다.

## 조용한 날은 아무 말도 하지 않는다

날이 바뀌어도 새 사건이 없으면 요약은 나가지 않는다. 날짜만 바뀌었다고 "어제 0번"을 보내면,
그 알림이 매일 울리는 알림이 되어 사람이 채널 전체를 읽지 않게 된다 — 이 저장소의 다른 알림도
같은 규칙을 따른다(아무 일 없으면 침묵).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime


@dataclass
class DailyDigest:
    """같은 종류의 사건을 하루 단위로 센다.

    `add()`가 돌려주는 것은 "지금 보낼 요약" 또는 `None`이다. 부르는 쪽은 그 하나만 보면 되고,
    날이 바뀌었는지는 여기서 판단한다 — 부르는 쪽마다 날짜를 다루면 자리마다 다르게 틀린다.
    """

    #: 지금 세고 있는 날. 비어 있으면 아직 아무것도 오지 않았다.
    day: date | None = None
    #: 그 날에 센 사건 수.
    counted: int = 0
    #: 종류별 셈 — 요약에 "무엇이 가장 많았나"를 적기 위해.
    kinds: dict[str, int] = field(default_factory=dict)

    def add(self, kind: str, *, now: datetime) -> tuple[date, int, dict[str, int]] | None:
        """사건 하나를 센다. 날이 바뀌었으면 **지난 날의 요약**을 돌려준다.

        요약을 돌려주는 시점이 "다음 사건이 왔을 때"인 이유: 이 프로세스에는 시계를 보고
        깨어나는 자리가 없다(웹 서버다). 타이머를 따로 두면 그 타이머가 죽는 날을 아무도
        모르므로, **사건이 오는 길 하나만** 쓴다.
        """
        today = now.date()
        finished: tuple[date, int, dict[str, int]] | None = None
        if self.day is not None and today != self.day and self.counted:
            finished = (self.day, self.counted, dict(self.kinds))
            self.counted = 0
            self.kinds = {}
        self.day = today
        self.counted += 1
        self.kinds[kind] = self.kinds.get(kind, 0) + 1
        return finished

    def pending(self) -> tuple[date, int, dict[str, int]] | None:
        """아직 보내지 않은 셈 — 프로세스가 내려갈 때 비우기 위해."""
        if self.day is None or not self.counted:
            return None
        return (self.day, self.counted, dict(self.kinds))

    def drain(self) -> tuple[date, int, dict[str, int]] | None:
        """셈을 꺼내고 비운다. 두 번 보내지 않게 꺼내는 것과 비우는 것을 한 번에 한다."""
        taken = self.pending()
        self.counted = 0
        self.kinds = {}
        return taken


def digest_lines(day: date, counted: int, kinds: dict[str, int]) -> list[str]:
    """요약 알림의 본문.

    종류를 많은 순으로 적는다 — 열 줄을 읽기 전에 무엇이 문제였는지 보이게. 여기서도
    **설명을 적지 않는다**(운영자 판단): 센 것만 적는다.
    """
    ordered = sorted(kinds.items(), key=lambda pair: (-pair[1], pair[0]))
    return [
        f"날짜: {day.isoformat()}",
        f"건수: {counted}",
        *[f"- {kind}: {count}" for kind, count in ordered],
    ]
