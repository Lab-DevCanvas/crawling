"""글 한 편을 **플랫폼에 올리는** 계약.

도메인은 "어디에 올리는가"만 알고 "어떻게 부르는가"는 모른다. 플랫폼마다 부르는 법이 전혀
다르고(두 번 나눠 올리는 곳, 서명을 요구하는 곳), 그것이 도메인에 들어오면 플랫폼을 더할
때마다 도메인을 고쳐야 한다.

## 왜 결과를 예외가 아니라 값으로 돌려주나

올라가는 곳이 네 곳 중 일부뿐인 것이 정상적인 결과다(셋은 앱 심사를 기다린다). 예외로 다루면
한 곳이 실패할 때 나머지가 함께 멈추고, 그러면 **올릴 수 있었던 곳에도 못 올린다.** 그래서 성공과 실패를 같은 모양으로
돌려주고, 부르는 쪽이 넷을 모아 한 번에 알린다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Protocol

#: 건너뜀으로 읽히는 말머리. **뜻을 정하는 이 자리가 글자를 소유한다.**
#:
#: 전에는 세 자리가 각자 적고 있었다(이 파일의 비교, 올리는 쪽의 문장 만들기, 상한 쪽의
#: 상수). 글자를 한 군데에서 바꾸면 나머지에서 만든 건너뜀이 조용히 **실패로** 바뀌고,
#: 그러면 기다리면 되는 것이 매일 네 건의 실패로 보고된다.
SKIP_PREFIX: Final = "건너뜀"


@dataclass(frozen=True)
class PublishResult:
    """올린 결과. 올리지 못한 것도 같은 모양으로 돌아온다."""

    platform: str
    #: 올라갔는가.
    posted: bool
    #: 올라갔으면 그 글의 주소. 알림에 싣는 것이 이것이다.
    url: str = ""
    #: 올리지 못했으면 왜인지. **사람이 읽고 손댈 수 있는 말**이어야 한다.
    reason: str = ""

    @property
    def skipped(self) -> bool:
        """키가 없거나 아직 켜지지 않아 **시도조차 하지 않은** 것인가.

        실패와 가른다. 실패는 손댈 곳이 있고, 건너뜀은 기다리면 되는 것이다 — 섞어 두면
        매일 네 건의 실패가 보고되어 그 보고를 아무도 보지 않게 된다.
        """
        return not self.posted and self.reason.startswith(SKIP_PREFIX)


class MarketingPublisherPort(Protocol):
    """한 플랫폼에 글을 올린다."""

    @property
    def platform(self) -> str:
        """플랫폼 이름. 선언(`marketing/platforms.toml`)과 같은 글자를 쓴다."""
        ...

    def has_credentials(self) -> bool:
        """이 플랫폼의 키가 들어왔는가.

        회차가 **올리기 전에 묻는 것**이 이것이고, 그 답이 `False`면 글을 만들기만 한다.
        선언에 켜는 칸이 없는 이유도 이것이다 — 키의 존재가 유일한 스위치다.

        왜 포트가 이것을 적어야 하는가: 적지 않았던 동안, 이 약속만 만족하는 두 번째 구현은
        **글을 만든 뒤에** `AttributeError`로 죽었다. 그러면 그 뒤의 플랫폼은 아예 돌지 않고
        앞의 플랫폼에는 이미 글이 올라간 채다 — 선언과 구현의 짝을 회차 시작 전에 보는
        검사가 있는 이유와 같은 사고인데, 다른 축에서 열려 있었다.
        """
        ...

    def publish(self, text: str) -> PublishResult:
        """올린다. **올리지 못해도 올리지 않는다** — 값으로 돌려준다."""
        ...
