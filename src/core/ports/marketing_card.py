"""올릴 **그림 한 장**을 얻는 약속.

역할/범위: 회차가 "이 소재의 카드를 다오"라고 묻는 자리다. 어떻게 그리는지(글꼴·색·크기)도,
어디에 두는지(폴더·주소)도 여기에 없다 — 구현이 가진다.

## 왜 포트를 따로 두는가

Instagram은 **글만으로 올라가지 않는다.** 그림이 없으면 그 플랫폼은 영원히 건너뛴다. 그렇다고
그림 그리는 일을 올리는 쪽에 두면, 올리는 쪽이 글꼴과 폴더와 공개 주소까지 알게 된다 — 그러면
"플랫폼 API를 아는 유일한 자리"라는 경계가 무너진다.

## 왜 실패를 값으로 돌려주는가

글꼴이 없거나 폴더에 쓸 수 없는 날이 온다. 그때 예외를 던지면 **그 회차 전체가 멈추고**, 그림이
필요 없는 나머지 세 플랫폼까지 함께 멈춘다. 그림은 한 플랫폼만 쓰는 것이므로 없으면 그 플랫폼만
건너뛰어야 한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class CardRequest:
    """카드 한 장에 들어갈 것. **링크는 없다** — 그림에 주소를 적지 않기로 했다."""

    #: 자리 이름(`오늘 새로 들어온 것` 등). 그날 왜 이 소재인지를 한 낱말로 말한다.
    slot_title: str
    #: 공고 제목. 가장 큰 글자이고, **이것만 읽혀도 성립해야 한다.**
    title: str
    #: 마감일을 사람이 읽는 말로. 상시 모집이면 그렇게 적힌 채로 온다.
    deadline: str
    #: 분야(`contest`·`activity` 등). 배경을 모형이 그릴 때 **제목 대신** 넘기는 값이다.
    category: str
    #: 소재 식별자. 이름을 **결정적으로** 짓는 데 쓴다 — 재시도가 새 파일을 쌓지 않게.
    item_id: str
    #: 어느 날의 카드인가. 이름에 함께 넣는다.
    day: str


@dataclass(frozen=True)
class Card:
    """그림 한 장의 결과. 만들지 못한 것도 같은 모양으로 돌아온다."""

    #: Meta가 가져갈 **공개 주소**. 비어 있으면 만들지 못한 것이다.
    url: str = ""
    #: 만들지 못했으면 왜인지. 사람이 읽고 손댈 수 있는 말이어야 한다.
    reason: str = ""
    #: 배경을 모형이 그렸는가. 한도에 걸려 템플릿으로 떨어진 날을 보고에 남기려고 둔다 —
    #: 조용히 떨어지면 "왜 요즘 배경이 다 똑같지"를 아무도 설명하지 못한다.
    model_background: bool = False

    @property
    def made(self) -> bool:
        return bool(self.url)


class MarketingCardPort(Protocol):
    """카드 한 장을 만들어 공개 주소를 돌려준다."""

    def card_for(self, request: CardRequest) -> Card:
        """만든다. **만들지 못해도 던지지 않는다** — 값으로 돌려준다."""
        ...
