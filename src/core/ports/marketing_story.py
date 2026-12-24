"""서비스 이야기 한 벌의 그림을 얻는 약속.

역할/범위: 회차가 "이 이야기의 그림을 다오"라고 묻는 자리다. 공고 카드뉴스(`marketing_card.py`)와 결과의
모양은 같고 담는 것이 다르다 — 공고가 아니라 **읽는 사람의 상황과 실제 화면**이다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from src.core.ports.marketing_card import Deck

#: 장의 종류. 선언(`marketing/stories.toml`)이 같은 글자를 쓴다.
COVER, TEXT, CHAT, SCREEN, OUTRO = "cover", "text", "chat", "screen", "outro"
SLIDE_KINDS = (COVER, TEXT, CHAT, SCREEN, OUTRO)


@dataclass(frozen=True)
class StorySlide:
    """이야기의 한 장."""

    kind: str
    #: 크게 적는 말. 줄바꿈은 선언한 그대로, `*별표*`로 감싼 말은 강조색.
    title: str
    #: 표지 위의 작은 말. 누구의 어떤 상황인가.
    kicker: str = ""
    #: 글 장의 항목 또는 말풍선의 질문.
    lines: tuple[str, ...] = ()
    #: 항목에 순서를 매기는가.
    numbered: bool = False
    #: 제목이나 화면을 설명하는 한 줄.
    note: str = ""
    #: 실제 화면 파일의 이름. 화면이 없는 장은 빈 글자.
    screen: str = ""
    #: 화면을 위에서 얼마나 내려 보여 주는가(화면 파일의 픽셀).
    top: int = 0
    #: 화면에서 눈여겨볼 곳의 위와 아래(화면 파일의 픽셀). 없으면 빈 값.
    mark: tuple[int, ...] = ()


@dataclass(frozen=True)
class StoryRequest:
    """이야기 한 벌."""

    #: 파일 이름에 넣는 날(ISO 날짜).
    day: str
    story_id: str
    slides: tuple[StorySlide, ...]
    brand: str
    #: 맺음 장에 적는 서비스 주소. **비어 있으면 그리지 않고 사유를 돌려준다.**
    site_url: str


class MarketingStoryPort(Protocol):
    """이야기 한 벌을 그려 공개 주소들을 돌려준다."""

    def story_for(self, request: StoryRequest) -> Deck:
        """만든다. **만들지 못해도 던지지 않는다** — 사유를 값으로 돌려준다."""
        ...
