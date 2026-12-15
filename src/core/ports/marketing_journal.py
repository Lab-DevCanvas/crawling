"""한 회차가 **무엇을 어떻게 올렸는지 바깥 일지에 남기는** 계약.

도메인은 "하루치 기록 한 장을 남긴다"만 알고 그것이 Notion인지 스프레드시트인지 모른다.
일지를 바꾸는 일이 회차 코드를 고치는 일이 되지 않게 하기 위함이다.

## 왜 올린 결과(`PublishResult`)를 그대로 넘기지 않는가

올린 결과는 **플랫폼을 부른 결과**이고, 일지에 남겨야 하는 것은 **그날 무엇이 어떻게 되었는가**다.
둘은 범위가 다르다 — 키가 없어 시도조차 않은 플랫폼, 상한에 걸려 건너뛴 플랫폼, 시험 실행이라
만들기만 한 글은 올린 결과가 아예 생기지 않지만 일지에는 **반드시 보여야 한다.** 그것이 보이지
않으면 "오늘 아무 일도 없었다"와 "오늘 조용히 멈췄다"가 같은 모양이 된다.

## 왜 실패를 예외로 올리지 않는가

일지는 **글이 이미 바깥에 올라간 뒤에** 쓴다. 거기서 예외로 죽으면 올라간 사실이 어디에도 남지
않고 알림도 가지 않는다. 그래서 성패를 값으로 돌려주고, 부르는 쪽이 회차 보고에 한 줄로 싣는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Final, Protocol

#: 한 플랫폼이 그날 어떤 처지였는가. **이 다섯 가지가 전부다.**
#:
#: 글자를 여기서 소유하는 이유: 일지의 칸과 보고의 문장이 같은 말을 써야 사람이 둘을 맞춰 볼 수
#: 있다. 두 곳이 각자 적으면 한쪽만 바뀌고, 그 어긋남은 "노션에는 올렸다는데 알림에는 실패"로만
#: 드러난다.
POSTED: Final = "올림"
TRIED_AND_FAILED: Final = "실패"
SKIPPED: Final = "건너뜀"
DRY_RUN: Final = "시험 실행"
NO_CREDENTIALS: Final = "접속 값 없음"

#: 일지에 쓰이는 모든 처지. 선언의 선택지와 이 목록이 같은지는 시험이 본다.
STATES: Final = (POSTED, TRIED_AND_FAILED, SKIPPED, DRY_RUN, NO_CREDENTIALS)


@dataclass(frozen=True)
class PlatformEntry:
    """한 플랫폼이 그날 어떻게 되었는가. 일지의 **칸 하나**에 해당한다."""

    platform: str
    #: `STATES` 중 하나.
    state: str
    #: 그 글의 제목(소재가 된 공고의 제목).
    title: str = ""
    #: 올라갔으면 그 글의 주소.
    url: str = ""
    #: 실제로 만들어진 글 전문. 꼬리말까지 포함한, **올라간 그대로**의 글.
    body: str = ""
    #: 올리지 못했으면 왜인지. 사람이 읽고 손댈 수 있는 말.
    reason: str = ""
    #: 소재가 된 공고의 식별자. 같은 공고가 다시 나가지 않았는지 사람이 볼 때 쓴다.
    item_id: str = ""


@dataclass(frozen=True)
class RoundEntry:
    """하루치 기록 한 장. 일지의 **줄 하나**에 해당한다."""

    day: date
    platforms: tuple[PlatformEntry, ...] = field(default_factory=tuple)
    #: 회차로 돌아가는 주소(n8n 실행이나 오케스트레이터 회차). 일지에서 로그로 가는 손잡이다.
    trace_url: str = ""

    @property
    def posted_count(self) -> int:
        return sum(1 for entry in self.platforms if entry.state == POSTED)


@dataclass(frozen=True)
class JournalResult:
    """일지에 남겼는가. **남기지 못한 것도 같은 모양으로 돌아온다.**"""

    recorded: bool
    #: 남긴 줄의 주소. 회차 보고에 싣는 것이 이것이다.
    url: str = ""
    #: 남기지 못했으면 왜인지.
    reason: str = ""


class MarketingJournalPort(Protocol):
    """하루치 기록을 바깥 일지에 남긴다."""

    def record(self, entry: RoundEntry) -> JournalResult:
        """하루치를 남긴다. **같은 날을 두 번 받으면 덮어쓴다.**

        덮어쓰는 이유: 회차는 하루에 두 번 깨어나고, 재시도까지 있다. 받을 때마다 줄을 만들면
        같은 날이 여러 줄로 쪼개져 "그날 무엇이 올라갔나"를 한눈에 볼 수 없게 된다.
        """
        ...
