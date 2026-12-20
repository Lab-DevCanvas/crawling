"""고른 공고들을 **플랫폼별 글 한 편**으로 만든다. 순수 로직.

역할/범위: `selection.pick()`이 고른 공고와 틀을 받아 글을 만든다. 파일을 읽지 않고 모델을
부르지 않는다 — 고정 문구는 틀(`marketing/templates/`)이, 분야 이름은 선언
(`marketing/digest.toml`)이 소유한다.

## 글의 모양 — 사람이 운영하는 정보 계정을 따른다

- **첫 줄이 무엇의 모음인지 말한다.** 피드에서는 첫 한두 줄만 보인다.
- **분야별로 묶고 번호를 붙인다.** 카드뉴스의 장 번호와 글의 번호가 같아서, 그림을 넘기다
  글을 보면 바로 같은 공고를 찾는다.
- 공고마다 **주최 · 대상 · 혜택 · 마감**만 적는다. 원장의 요약 전문을 싣지 않는다 — 읽히지
  않는다.
- 마감은 날짜와 남은 날을 함께 적는다(`12/27(토) 마감 · D-7`).

## 넘치면 무엇을 줄이는가

공고 수를 줄인다. 한 공고의 글을 반쯤 자르는 것보다 공고 하나를 빼는 것이 낫다 — 잘린 공고는
읽는 사람이 할 수 있는 일이 없다.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Final

from src.core.services.marketing.composing import TemplateError, clean_text, one_line, render
from src.core.services.marketing.selection import CLOSING, Pick, grouped

WEEKDAYS: Final = "월화수목금토일"
#: 원 문자 번호. 글과 카드의 번호가 같은 모양이어야 서로 찾기 쉽다.
CIRCLED: Final = "①②③④⑤⑥⑦⑧⑨⑩"
#: 공고 한 건의 칸 하나에 쓰는 최대 글자 수.
FACT_MAX: Final = 40
#: 짧은 글(Threads·X)에서 제목에 쓰는 최대 글자 수.
SHORT_TITLE_MAX: Final = 26
#: 대상 칸에 아무 제한이 없을 때 원장이 주는 말. 정보가 없으므로 싣지 않는다.
EVERYONE: Final = "누구나"
#: 원장의 "대상" 값이 실제로는 고용 구분(신입·경력)인 분야.
KIND_NOT_TARGET: Final = frozenset({"job", "internship"})
#: 원장 글자에 섞여 오는 한자와 그 한글. 카드 글꼴에는 이 한자들이 없다.
SUBSTITUTES: Final = {"外": "외", "內": "내", "約": "약", "名": "명", "等": "등", "株": "주"}


@dataclass(frozen=True)
class Label:
    name: str
    emoji: str
    color: str


def labels_from(declared: Mapping[str, Any]) -> dict[str, Label]:
    return {
        key: Label(name=str(value["name"]), emoji=str(value["emoji"]), color=str(value["color"]))
        for key, value in declared.items()
    }


def label_of(category: str, labels: Mapping[str, Label]) -> Label:
    return labels.get(category) or Label(name=category or "기타", emoji="📌", color="#495057")


def short_date(day: date) -> str:
    return f"{day.month}/{day.day}({WEEKDAYS[day.weekday()]})"


def long_date(day: date) -> str:
    return f"{day.month}월 {day.day}일 ({WEEKDAYS[day.weekday()]})"


def deadline_line(entry: Pick, today: date) -> str:
    """마감 안내. 마감일을 모르는 공고를 상시 모집으로 적지 않는다."""
    item = entry.item
    if item.deadline is None:
        return "상시 모집" if item.always_open else "마감일은 원문에서 확인"
    left = (item.deadline - today).days
    return f"{short_date(item.deadline)} 마감 · D-{left}" if left > 0 else "오늘 마감"


def d_day(entry: Pick, today: date) -> str:
    left = entry.days_left(today)
    if left is None:
        return "상시"
    return f"D-{left}" if left > 0 else "D-DAY"


#: 원장 값 앞에 붙어 오는 글머리 기호. 칸 안에서는 뜻이 없다.
_BULLETS: Final = "❍○●■□▶▷◆◇-*※•·> "


def fact(text: str) -> str:
    """칸 하나에 들어갈 길이로. 줄바꿈이 섞인 원장 값을 한 줄로 펴고 글머리 기호를 턴다."""
    text = readable(text).replace(" ,", ",").lstrip(_BULLETS)
    # "1등: 각 부문"처럼 칸 이름 뒤에 다시 쌍점이 오면 겹쳐 읽힌다.
    text = re.sub(r"^(\S{1,8}):\s*", r"\1 ", text)
    return one_line(text, limit=FACT_MAX)


def shorten(title: str, limit: int = SHORT_TITLE_MAX) -> str:
    """낱말 경계에서 줄인다. 낱말 가운데서 자르면 뜻이 끊긴다(`인…`)."""
    title = clean_text(title)
    if len(title) <= limit:
        return title
    window = title[: limit - 1]
    cut = window.rfind(" ")
    return (window[:cut] if cut >= limit // 2 else window).rstrip(" ,·|-") + "…"


def shown_title(item: Any) -> str:
    """게시물에 찍는 제목. 지역은 제목에 덧붙이지 않고 따로 적는다(`지역` 줄, 카드의 지역 표시)."""
    return readable(item.title)


def readable(text: str) -> str:
    """원장 글자를 게시물에 쓸 모양으로. 한국어 글에 섞여 오는 한자 몇 개를 한글로 바꾼다."""
    text = clean_text(text)
    for old, new in SUBSTITUTES.items():
        text = text.replace(old, new)
    return text


def count_line(picks: Sequence[Pick]) -> str:
    closing = sum(1 for one in picks if one.kind == CLOSING)
    fresh = len(picks) - closing
    parts = []
    if closing:
        parts.append(f"마감 임박 {closing}")
    if fresh:
        parts.append(f"새로 열린 공고 {fresh}")
    return " · ".join(parts)


def headline(picks: Sequence[Pick], *, audience: str) -> str:
    """표지 제목과 같은 말을 쓴다 — 그림과 글이 다른 말을 하면 같은 게시물로 읽히지 않는다."""
    return f"{audience} 필독 · 오늘 챙길 공고 {len(picks)}건"


def full_sections(picks: Sequence[Pick], today: date, labels: Mapping[str, Label]) -> str:
    """분야별 묶음, 공고마다 주최·대상·혜택·마감. Instagram과 LinkedIn이 쓴다."""
    blocks: list[str] = []
    number = 0
    for category, entries in grouped(picks):
        label = label_of(category, labels)
        lines = [f"{label.emoji} {label.name}"]
        for entry in entries:
            item = entry.item
            mark = " 🔥" if entry.kind == CLOSING else " 🆕"
            lines.append(f"{CIRCLED[number]} {shown_title(item)}{mark}")
            if item.organization and item.organization not in item.title:
                lines.append(f"· 주최: {fact(item.organization)}")
            if getattr(item, "region", ""):
                lines.append(f"· 지역: {item.region}")
            if item.target and item.target != EVERYONE:
                row = "구분" if item.category in KIND_NOT_TARGET else "대상"
                lines.append(f"· {row}: {fact(item.target)}")
            if item.benefit:
                lines.append(f"· 혜택: {fact(item.benefit)}")
            lines.append(f"· 마감: {deadline_line(entry, today).replace(' 마감 · ', ' · ')}")
            number += 1
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def compact_sections(picks: Sequence[Pick], today: date, labels: Mapping[str, Label]) -> str:
    """분야별 묶음, 공고마다 제목과 남은 날 한 줄. Threads와 X가 쓴다."""
    blocks: list[str] = []
    number = 0
    for category, entries in grouped(picks):
        label = label_of(category, labels)
        lines = [f"{label.emoji} {label.name}"]
        for entry in entries:
            lines.append(
                f"{CIRCLED[number]} {shorten(shown_title(entry.item))} ({d_day(entry, today)})"
            )
            number += 1
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def link_lines(picks: Sequence[Pick]) -> list[str]:
    """번호와 원문 주소. 글의 번호와 같은 순서다."""
    return [
        f"{CIRCLED[index]} {shorten(shown_title(entry.item), 22)}\n{entry.item.link}"
        for index, entry in enumerate(picks)
    ]


def link_posts(
    picks: Sequence[Pick], *, max_chars: int, heading: str, max_links: int | None = None
) -> list[str]:
    """원문 주소를 상한에 맞춰 여러 편으로 나눈다. 댓글로 이어 붙이는 데 쓴다.

    이어지는 댓글도 혼자 보일 수 있으므로 머리말(`… (이어서)`)을 붙인다. 머리말까지 넣고 글자
    상한을 지키고, 한 편의 주소는 `max_links`개까지만 넣는다(주소 개수를 따로 거절하는 플랫폼이
    있다). 주소 한 줄이 상한보다 길면 그 줄은 혼자 한 편이 된다(주소는 자를 수 없다).
    """
    follow = f"{heading} (이어서)"
    limit = max_links if max_links and max_links > 0 else len(picks) or 1
    posts: list[str] = []
    current, count = "", 0
    for line in link_lines(picks):
        head = heading if not posts else follow
        candidate = f"{current}\n\n{line}" if current else f"{head}\n\n{line}"
        if current and (len(candidate) > max_chars or count >= limit):
            posts.append(current)
            current, count = f"{follow}\n\n{line}", 1
        else:
            current, count = candidate, count + 1
    if current:
        posts.append(current)
    return posts


STYLES: Final[dict[str, Callable[[Sequence[Pick], date, Mapping[str, Label]], str]]] = {
    "full": full_sections,
    "compact": compact_sections,
}


def compose(
    template: str,
    picks: Sequence[Pick],
    *,
    today: date,
    labels: Mapping[str, Label],
    style: str,
    brand: str,
    audience: str,
    hashtags: str,
    max_chars: int,
    min_size: int,
    measure: Callable[[str], int] = len,
) -> tuple[str, list[Pick]]:
    """글 한 편과 실제로 실린 공고들. 넘치면 뒤에서부터 공고를 뺀다.

    `min_size`건 밑으로 줄어야 맞으면 **거절한다** — 그만큼 짧은 틀이라면 틀을 고칠 일이다.
    """
    if style not in STYLES:
        raise TemplateError(f"모르는 글 모양 `{style}` — 쓸 수 있는 것: {', '.join(STYLES)}")
    kept = list(picks)
    last: TemplateError | None = None
    while len(kept) >= max(1, min_size):
        values = {
            "date": long_date(today),
            "headline": headline(kept, audience=audience),
            "count_line": count_line(kept),
            "sections": STYLES[style](kept, today, labels),
            "links": "\n\n".join(link_lines(kept)),
            "hashtags": hashtags,
            "brand": brand,
        }
        try:
            return render(template, values, max_chars=max_chars, measure=measure), kept
        except TemplateError as error:
            if "상한" not in str(error):
                raise
            last = error
            kept = kept[:-1]
    raise TemplateError(f"공고를 {min_size}건으로 줄여도 넘친다 — {last}")


def hashtags_for(
    picks: Sequence[Pick],
    tails: Mapping[str, str],
    default: str,
    *,
    base: str = "",
    limit: int = 15,
) -> str:
    """실린 분야들의 꼬리말을 겹치지 않게 모으고, 늘 붙는 꼬리말(`base`)을 뒤에 더한다."""
    seen: list[str] = []
    for entry in picks:
        for tag in (tails.get(entry.item.category) or default).split():
            if tag not in seen:
                seen.append(tag)
    for tag in base.split():
        if tag not in seen:
            seen.append(tag)
    return " ".join(seen[:limit])
