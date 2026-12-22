"""올릴 **카드뉴스 한 벌**(여러 장)을 얻는 약속.

역할/범위: 회차가 "이 공고들의 카드뉴스를 다오"라고 묻는 자리다. 어떻게 그리는지(글꼴·색·크기)도,
어디에 두는지(폴더·주소)도 여기에 없다 — 구현이 가진다.

## 왜 포트를 따로 두는가

Instagram은 **글만으로 올라가지 않는다.** 그렇다고 그림 그리는 일을 올리는 쪽에 두면, 올리는
쪽이 글꼴과 폴더와 공개 주소까지 알게 된다 — 그러면 "플랫폼 API를 아는 유일한 자리"라는
경계가 무너진다.

## 왜 실패를 값으로 돌려주는가

글꼴이 없거나 폴더에 쓸 수 없는 날이 온다. 그때 예외를 던지면 **그 회차 전체가 멈추고**, 그림이
필요 없는 플랫폼까지 함께 멈춘다. 없으면 그림이 필요한 플랫폼만 건너뛰어야 한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class Slide:
    """공고 한 장에 들어갈 것. **원문 주소는 없다** — 그림의 주소는 눌리지 않고, 원문 주소는 길다.
    그림에 적는 주소는 서비스 주소 하나다(`DeckRequest.site_url`)."""

    #: 분야 이름(`공모전` 등)과 색.
    category: str
    color: str
    #: 왜 실렸는가: `closing`(마감 임박) 또는 `new`(새로 열림).
    kind: str
    #: 남은 날(`D-7`, `상시`).
    d_day: str
    title: str
    organization: str = ""
    target: str = ""
    benefit: str = ""
    #: 접수 기간을 사람이 읽는 말로(`12/15(월) ~ 12/27(토)`).
    period: str = ""
    #: 지역 한정 공고의 지역(`서울`). 전국이면 빈 글자.
    region: str = ""
    #: `target`이 대상이 아니라 고용 구분(신입·경력)인가.
    target_is_kind: bool = False
    #: 아래 띠에 크게 적는 마감(`12월 27일 (토)`, `상시 모집`).
    deadline: str = ""


@dataclass(frozen=True)
class DeckRequest:
    """카드뉴스 한 벌에 들어갈 것."""

    #: 어느 날의 카드인가(ISO 날짜). 파일 이름에 넣는다.
    day: str
    #: 표지에 적는 날짜(`12월 20일 (일)`).
    date_text: str
    #: 표지의 대상(`대학생·취준생`).
    audience: str
    #: 표지의 개수 줄(`마감 임박 3 · 새로 열린 공고 4`).
    count_text: str
    #: 표지에 보여 줄 분야 이름과 색, 건수.
    categories: tuple[tuple[str, str, int], ...]
    slides: tuple[Slide, ...]
    #: 이 벌을 가르는 열쇠. 같은 열쇠면 같은 파일 이름이 되어 재시도가 새 파일을 쌓지 않는다.
    key: str = ""
    brand: str = ""
    #: 서비스가 무엇인지 한 줄. 마무리 장에 서비스 이름과 함께 그린다.
    tagline: str = ""
    #: 우리 서비스 주소. 마무리 장과 공고 장 바닥에 그린다 — **비어 있으면 그리지 않고 사유를
    #: 돌려준다.** 주소 없는 카드가 조용히 올라가면 게시물이 서비스로 가는 길을 잃는다.
    site_url: str = ""
    extra: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Deck:
    """카드뉴스 한 벌의 결과. 만들지 못한 것도 같은 모양으로 돌아온다."""

    #: Meta가 가져갈 **공개 주소들**, 넘기는 순서대로. 비어 있으면 만들지 못한 것이다.
    urls: tuple[str, ...] = ()
    #: 만들지 못했으면 왜인지. 사람이 읽고 손댈 수 있는 말이어야 한다.
    reason: str = ""

    @property
    def made(self) -> bool:
        return bool(self.urls)


class MarketingCardPort(Protocol):
    """카드뉴스 한 벌을 만들어 공개 주소들을 돌려준다."""

    def deck_for(self, request: DeckRequest) -> Deck:
        """만든다. **만들지 못해도 던지지 않는다** — 값으로 돌려준다."""
        ...
