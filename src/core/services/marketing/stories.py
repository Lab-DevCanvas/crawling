"""서비스 이야기를 읽고, 오늘 올릴 하나를 고르고, 글을 만든다 — 바깥을 모르는 규칙만.

역할/범위: 선언(`marketing/stories.toml`)의 모양과 순서 규칙. 원장을 읽거나 그림을 그리거나 올리는 일은
하지 않는다.
"""

from __future__ import annotations

import urllib.parse
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Final

from src.core.ports.marketing_story import SCREEN, SLIDE_KINDS, StorySlide
from src.shared.errors.base import ConfigurationError

#: 글에서 서비스 주소가 들어갈 자리. 없는 글은 읽는 사람을 어디로도 데려가지 못한다.
LINK_SLOT = "{link}"

#: 이야기가 모자라게 될 날보다 며칠 먼저 말하는가. 화면을 다시 찍을 시간이다.
NOTICE_DAYS: Final = 10


class StoryError(ConfigurationError):
    """선언이 틀렸다. 고칠 곳은 `marketing/stories.toml`이다."""

    code = "MARKETING_STORY"


@dataclass(frozen=True)
class StoryRules:
    every_days: int
    repeat_after_days: int
    hours_after_digest: int


@dataclass(frozen=True)
class Story:
    id: str
    #: 서비스 안의 어느 화면으로 보내는가(`/search`).
    path: str
    #: 플랫폼 이름 → 글.
    texts: Mapping[str, str]
    slides: tuple[StorySlide, ...]
    hashtags: str = ""
    #: 이 날까지만 올린다. 이야기와 그 화면들의 날 가운데 가장 이른 것이다.
    until: date | None = None


def rules_from(declared: Mapping[str, Any]) -> StoryRules:
    return StoryRules(**{name: int(declared[name]) for name in StoryRules.__dataclass_fields__})


def stories_from(declared: Mapping[str, Any], *, platforms: Sequence[str]) -> tuple[Story, ...]:
    """선언의 이야기들. 틀린 곳이 하나라도 있으면 어느 이야기의 무엇인지 말하고 멈춘다."""
    screens = declared["screens"]
    stories = tuple(_story(one, screens, platforms) for one in declared["stories"])
    if len({one.id for one in stories}) != len(stories):
        raise StoryError("이름이 같은 이야기가 있다")
    return stories


def _story(raw: Mapping[str, Any], screens: Mapping[str, Any], platforms: Sequence[str]) -> Story:
    name = str(raw["id"])
    texts = {one: str(raw.get(one, "")).strip() for one in platforms}
    for platform, text in texts.items():
        if text.count(LINK_SLOT) != 1:
            raise StoryError(f"`{name}`의 {platform} 글에 {LINK_SLOT} 자리가 하나가 아니다")
    ends = [raw["until"]] if raw.get("until") else []
    slides = []
    for one in raw["slides"]:
        if one["kind"] not in SLIDE_KINDS:
            raise StoryError(f"`{name}`에 모르는 장이 있다: {one['kind']}")
        shown = str(one.get("screen", ""))
        if shown and shown not in screens:
            raise StoryError(f"`{name}`이 선언에 없는 화면을 쓴다: {shown}")
        if shown:
            ends.append(screens[shown]["until"])
        slides.append(
            StorySlide(
                kind=str(one["kind"]),
                title=str(one["title"]),
                kicker=str(one.get("kicker", "")),
                lines=tuple(str(line) for line in one.get("lines", ())),
                numbered=bool(one.get("numbered", False)),
                note=str(one.get("note", "")),
                screen=str(screens[shown]["file"]) if shown else "",
                top=int(one.get("top", 0)),
                mark=tuple(int(at) for at in one.get("mark", ())),
            )
        )
    return Story(
        id=name,
        path=str(raw["path"]),
        texts=texts,
        slides=tuple(slides),
        hashtags=str(raw.get("hashtags", "")).strip(),
        until=min(ends) if ends else None,
    )


def waits(
    rules: StoryRules,
    *,
    now: datetime,
    last_story: datetime | None,
    last_digest: datetime | None,
) -> str:
    """아직 올릴 때가 아니면 그 까닭. 올릴 때면 빈 글자.

    날짜로 센다. 시각으로 세면 회차가 몇 분 일찍 끝난 날 하루가 밀리고, 밀린 하루는 돌아오지 않는다.
    """
    if last_story and now.date() < last_story.date() + timedelta(days=rules.every_days):
        return f"{rules.every_days}일에 한 편이다(지난 편 {last_story.date().isoformat()})"
    if last_digest and now < last_digest + timedelta(hours=rules.hours_after_digest):
        return "공고 모음을 올린 지 얼마 되지 않았다"
    return ""


def choose(
    stories: Sequence[Story],
    *,
    last_posted: Mapping[str, datetime],
    rules: StoryRules,
    now: datetime,
) -> Story | None:
    """올린 적 없는 것이 먼저(선언한 순서), 그다음은 올린 지 가장 오래된 것. 없으면 None."""
    today = now.date()
    fresh = [one for one in stories if one.until is None or today <= one.until]
    never = [one for one in fresh if one.id not in last_posted]
    if never:
        return never[0]
    rested = [
        one
        for one in fresh
        if last_posted[one.id].date() + timedelta(days=rules.repeat_after_days) <= today
    ]
    return min(rested, key=lambda one: last_posted[one.id], default=None)


def running_out(stories: Sequence[Story], *, rules: StoryRules, today: date) -> str:
    """곧 남은 이야기로 한 바퀴를 채우지 못하면 사람이 할 일. 채우면 빈 글자.

    오늘이 아니라 `NOTICE_DAYS` 뒤를 본다. 비고 나서 말하면 다시 찍는 동안 올릴 것이 없다.
    """
    soon = today + timedelta(days=NOTICE_DAYS)
    old = [one.id for one in stories if one.until is not None and one.until < soon]
    if (len(stories) - len(old)) * rules.every_days >= rules.repeat_after_days:
        return ""
    return (
        f"화면의 날짜가 다 돼 곧 올릴 이야기가 모자란다({', '.join(old) or '선언이 적다'}) — "
        "`marketing/screens`를 다시 찍고 `stories.toml`의 날짜를 미룬다"
    )


def tracked_link(site_url: str, *, path: str = "/", source: str, campaign: str) -> str:
    """어느 게시물이 데려왔는지 알 수 있는 주소. 눌리는 플랫폼에서만 쓴다."""
    query = urllib.parse.urlencode({"utm_source": source, "utm_campaign": campaign})
    joined = "&" if "?" in path else "?"
    return f"{site_url.rstrip('/')}{path if path != '/' else ''}{joined}{query}"


def story_text(story: Story, platform: str, *, link: str, max_hashtags: int, max_chars: int) -> str:
    """그 플랫폼에 올릴 글."""
    tails = " ".join(story.hashtags.split()[:max_hashtags])
    text = "\n\n".join(
        part for part in (story.texts[platform].replace(LINK_SLOT, link), tails) if part
    )
    if len(text) > max_chars:
        raise StoryError(f"`{story.id}`의 {platform} 글이 {len(text)}자다(상한 {max_chars}자)")
    return text


def shown_slides(story: Story, *, only_screens: bool) -> tuple[StorySlide, ...]:
    """그 플랫폼에 올릴 장들. 글이 앞서는 플랫폼에는 실제 화면만 곁들인다."""
    if not only_screens:
        return story.slides
    return tuple(one for one in story.slides if one.kind == SCREEN)
