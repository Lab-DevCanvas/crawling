"""서비스 이야기 — 선언이 실제로 올릴 수 있는 모양인지, 언제 무엇을 올리는지."""

from __future__ import annotations

import tomllib
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import mongomock
import pytest
from PIL import Image

from scripts.marketing.story_round import STORY_KIND, StoryRound
from src.core.ports.marketing_card import Deck
from src.core.ports.marketing_publisher import PublishResult
from src.core.ports.marketing_story import COVER, OUTRO, SCREEN, StoryRequest
from src.core.services.marketing.limits import POSTS_COLLECTION
from src.core.services.marketing.stories import (
    NOTICE_DAYS,
    Story,
    StoryError,
    StoryRules,
    choose,
    rules_from,
    running_out,
    shown_slides,
    stories_from,
    story_text,
    tracked_link,
    waits,
)
from src.infra.marketing.story_cards import story_cards_from

MARKETING = Path(__file__).resolve().parents[2] / "marketing"
SITE = "https://site.example"
NOW = datetime(2026, 12, 25, 9, 30, tzinfo=UTC)
RULES = StoryRules(every_days=3, repeat_after_days=24, hours_after_digest=3)


def _toml(name: str) -> dict[str, Any]:
    return tomllib.loads((MARKETING / name).read_text(encoding="utf-8"))


DECLARED = _toml("stories.toml")
PLATFORMS = {
    n: one for n, one in _toml("platforms.toml")["platforms"].items() if one.get("stories")
}
STORIES = stories_from(DECLARED, platforms=list(PLATFORMS))


# ── 선언 ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("story", STORIES, ids=lambda one: one.id)
def test_every_story_fits_every_platform(story: Story):
    for name, declared in PLATFORMS.items():
        link = tracked_link(SITE + "x" * 30, path=story.path, source=name, campaign=story.id)
        text = story_text(
            story,
            name,
            link=link,
            max_hashtags=declared["max_hashtags"],
            max_chars=declared["max_chars"],
        )
        assert link in text
        assert text.count("#") <= declared["max_hashtags"]
    assert 2 <= len(story.slides) <= 10
    assert (story.slides[0].kind, story.slides[-1].kind) == (COVER, OUTRO)
    assert "OP FINDER" not in story.slides[0].title, "표지는 읽는 사람의 상황으로 연다"
    assert shown_slides(story, only_screens=True), "실제 화면이 없는 이야기는 광고 문구일 뿐이다"
    assert all(one.screen for one in story.slides if one.kind in (COVER, SCREEN))


def test_every_declared_screen_is_a_file():
    files = {one["file"] for one in DECLARED["screens"].values()}
    assert files == {one.name for one in (MARKETING / "screens").iterdir()}
    for name in files:
        with Image.open(MARKETING / "screens" / name) as shot:
            assert shot.width == 900


def test_stories_fill_a_whole_turn_until_the_screens_get_old():
    """한 바퀴가 쉬는 날수보다 짧으면 올릴 이야기가 없는 날이 온다."""
    rules = rules_from(DECLARED["rules"])
    soonest = sorted(one.until for one in STORIES if one.until)[1]
    assert running_out(STORIES, rules=rules, today=soonest - timedelta(days=NOTICE_DAYS)) == ""
    assert "stories.toml" in running_out(STORIES, rules=rules, today=date(2030, 1, 1))


@pytest.mark.parametrize(
    "broken",
    [
        {"threads": "주소 없는 글"},
        {"slides": [{"kind": "video", "title": "x"}]},
        {"slides": [{"kind": "screen", "title": "x", "screen": "nope"}]},
    ],
)
def test_a_wrong_declaration_is_named(broken):
    raw = {**DECLARED["stories"][0], **broken}
    with pytest.raises(StoryError, match=raw["id"]):
        stories_from({**DECLARED, "stories": [raw]}, platforms=list(PLATFORMS))


# ── 순서와 때 ─────────────────────────────────────────────────────────────


def _story(name: str, until: date | None = None) -> Story:
    slides = STORIES[0].slides
    return Story(name, "/search", {"threads": "글 {link}"}, slides, until=until)


def test_new_stories_go_first_then_the_oldest():
    stories = [_story("a"), _story("b"), _story("c")]
    assert choose(stories, last_posted={"a": NOW}, rules=RULES, now=NOW).id == "b"
    ages = {"a": NOW - timedelta(days=30), "b": NOW - timedelta(days=40), "c": NOW}
    assert choose(stories, last_posted=ages, rules=RULES, now=NOW).id == "b"
    assert choose(stories, last_posted=dict.fromkeys("abc", NOW), rules=RULES, now=NOW) is None


def test_a_story_with_an_old_screen_rests():
    stories = [_story("a", until=date(2026, 12, 24)), _story("b", until=date(2026, 12, 25))]
    assert choose(stories, last_posted={}, rules=RULES, now=NOW).id == "b"


def test_it_waits_for_its_day_and_for_the_digest():
    def why(story: datetime | None, digest: datetime | None) -> str:
        return waits(RULES, now=NOW, last_story=story, last_digest=digest)

    assert why(NOW - timedelta(days=2), None)
    assert why(None, NOW - timedelta(hours=1))
    # 사흘 전 저녁에 몇 분 늦게 올렸어도 오늘은 사흘째다.
    assert not why(NOW - timedelta(days=3) + timedelta(minutes=20), NOW - timedelta(hours=6))
    assert not why(None, None)


# ── 회차 ──────────────────────────────────────────────────────────────────


class _Cards:
    def __init__(self, reason: str = "") -> None:
        self.asked: list[StoryRequest] = []
        self.reason = reason

    def story_for(self, request: StoryRequest) -> Deck:
        self.asked.append(request)
        return Deck(reason=self.reason) if self.reason else Deck(urls=("https://x/1.png",))


class _Publisher:
    def __init__(self, posted: bool = True) -> None:
        self.sent: list[str] = []
        self.posted = posted

    def publish(self, text: str, *, images=(), replies=()) -> PublishResult:
        self.sent.append(text)
        return PublishResult(platform="threads", posted=self.posted, url="u", post_id="p")


def _round(database: Any, cards: Any, now: datetime = NOW) -> StoryRound:
    return StoryRound(database, STORIES, RULES, cards, "OP FINDER", SITE, now=now)


def test_a_story_goes_out_once_and_is_remembered():
    database, publisher, cards = mongomock.MongoClient()["x"], _Publisher(), _Cards()
    threads = PLATFORMS["threads"]
    first = _round(database, cards).run("threads", threads, publisher)
    assert first.result.posted and first.story.id == STORIES[0].id
    assert "utm_source=threads&utm_campaign=story-" in publisher.sent[0]
    assert {one.kind for one in cards.asked[0].slides} == {SCREEN}
    row = database[POSTS_COLLECTION].find_one()
    assert (row["kind"], row["story_id"], row["post_key"]) == (STORY_KIND, first.story.id, "p")

    again = _round(database, cards).run("threads", threads, publisher)
    assert again.result is None and not again.trouble and len(publisher.sent) == 1
    later = _round(database, cards, NOW + timedelta(days=3)).run("threads", threads, publisher)
    assert later.story.id == STORIES[1].id


def test_where_links_do_not_open_the_address_stays_short():
    cards = _Cards()
    outcome = _round(mongomock.MongoClient()["x"], cards).run(
        "instagram", PLATFORMS["instagram"], None
    )
    assert SITE in outcome.text and "utm_" not in outcome.text
    assert len(cards.asked[0].slides) == len(outcome.story.slides)


def test_without_pictures_or_when_refused_nothing_is_remembered():
    database = mongomock.MongoClient()["x"]
    lost = _round(database, _Cards("글꼴이 없다")).run(
        "threads", PLATFORMS["threads"], _Publisher()
    )
    assert lost.trouble and lost.result is None
    refused = _round(database, _Cards()).run("threads", PLATFORMS["threads"], _Publisher(False))
    assert not refused.result.posted
    assert database[POSTS_COLLECTION].count_documents({}) == 0


def test_the_notice_comes_before_the_first_empty_day():
    """이야기가 비는 날보다 먼저 올린 날에 알려야 화면을 다시 찍을 수 있다."""
    rules, posted, told = rules_from(DECLARED["rules"]), {}, None
    day = datetime(2026, 12, 25, 9, tzinfo=UTC)
    for _ in range(120):
        rested = not posted or day - max(posted.values()) >= timedelta(days=rules.every_days)
        if rested:
            found = choose(STORIES, last_posted=posted, rules=rules, now=day)
            if found is None:
                break
            posted[found.id] = day
            if told is None and running_out(STORIES, rules=rules, today=day.date()):
                told = day
        day += timedelta(days=1)
    assert told and told < day


def test_a_thin_supply_is_told_once_when_a_story_goes_out():
    late = max(one.until for one in STORIES if one.until)
    now = datetime(late.year, late.month, late.day, 9, tzinfo=UTC)
    outcome = _round(mongomock.MongoClient()["x"], _Cards(), now).run(
        "threads", PLATFORMS["threads"], _Publisher()
    )
    assert outcome.result.posted and outcome.trouble and "stories.toml" in outcome.note
    empty = _round(mongomock.MongoClient()["x"], _Cards(), now + timedelta(days=1)).run(
        "threads", PLATFORMS["threads"], _Publisher()
    )
    assert empty.result is None and not empty.trouble


def test_a_path_with_a_filter_keeps_it():
    link = tracked_link(SITE, path="/c?a=1", source="threads", campaign="x")
    assert link == f"{SITE}/c?a=1&utm_source=threads&utm_campaign=x"


# ── 그림 ──────────────────────────────────────────────────────────────────


def test_no_font_or_no_address_draws_nothing(tmp_path: Path):
    cards = _toml("cards.toml")
    cards["output"]["directory"] = str(tmp_path / "out")
    cards["font"] = dict.fromkeys(cards["font"], str(tmp_path / "none.otf"))
    drawer = story_cards_from(DECLARED, cards, screens=MARKETING / "screens")
    request = StoryRequest("2026-12-25", "a", STORIES[0].slides, "OP FINDER", SITE)
    assert "재료" in drawer.story_for(request).reason
    assert (
        "주소"
        in drawer.story_for(
            StoryRequest("2026-12-25", "a", STORIES[0].slides, "OP FINDER", "")
        ).reason
    )
    assert not (tmp_path / "out").exists()
