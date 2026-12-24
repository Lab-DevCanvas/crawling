"""서비스 이야기 회차 — 공고 모음을 올린 뒤, 때가 되면 이야기 하나를 올린다.

역할/범위: 무엇을 언제 올리는지의 규칙은 `src/core/services/marketing/stories.py`, 그림은
`src/infra/marketing/story_cards.py`, 올리는 일은 공고 모음과 같은 구현이 한다. 여기는 원장을 읽고
그것들을 잇는다. 부르는 쪽(`run_round.py`)이 보고·일지·쪽지를 함께 남긴다.

이야기는 원장에 `kind: "story"`로 남는다. 공고 모음의 "하루 한 편"과 서로를 막지 않아야 하기 때문이다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final

from src.core.ports.marketing_publisher import PublishResult
from src.core.ports.marketing_story import MarketingStoryPort, StoryRequest
from src.core.services.marketing.limits import POSTS_COLLECTION, cap_of, cap_reason, month_key
from src.core.services.marketing.stories import (
    Story,
    StoryRules,
    choose,
    expired,
    shown_slides,
    story_text,
    tracked_link,
    waits,
)

STORY_KIND: Final = "story"


@dataclass(frozen=True)
class StoryOutcome:
    """한 플랫폼에서 일어난 일. 셋 가운데 하나다 — 올렸거나 실패했거나, 쉬었거나."""

    platform: str
    story: Story | None = None
    text: str = ""
    result: PublishResult | None = None
    #: 쉬었거나 만들지 못한 까닭.
    note: str = ""
    #: 사람이 손대야 하는 것인가. 아직 때가 아닌 것은 아니다.
    trouble: bool = False

    @property
    def title(self) -> str:
        return f"서비스 이야기 · {self.story.id}" if self.story else ""


@dataclass(frozen=True)
class StoryRound:
    """플랫폼 하나씩 돈다."""

    database: Any
    stories: Sequence[Story]
    rules: StoryRules
    cards: MarketingStoryPort
    brand: str
    site_url: str
    now: datetime = field(default_factory=lambda: datetime.now(UTC))

    def run(self, platform: str, declared: Mapping[str, Any], publisher: Any) -> StoryOutcome:
        """`publisher`가 없으면 글과 그림을 만들기만 한다."""
        last_story, last_digest = self._last(platform)
        if publisher and (
            why := waits(self.rules, now=self.now, last_story=last_story, last_digest=last_digest)
        ):
            return StoryOutcome(platform, note=why)
        story = choose(
            self.stories, last_posted=self._told(platform), rules=self.rules, now=self.now
        )
        if story is None:
            resting = ", ".join(expired(self.stories, today=self.now.date())) or "없음"
            return StoryOutcome(
                platform,
                note=f"올릴 이야기가 없다. 화면이 오래돼 쉬는 이야기: {resting} — "
                "`marketing/screens`를 다시 찍고 `stories.toml`의 날짜를 미룬다",
                trouble=True,
            )
        if publisher and (cap := cap_of(declared)):
            posted = self.database[POSTS_COLLECTION].distinct(
                "post_key", {"platform": platform, "month": month_key(self.now.date())}
            )
            if blocked := cap_reason(platform, posted=len(posted), cap=cap):
                return StoryOutcome(platform, story, note=blocked)

        link = (
            tracked_link(
                self.site_url, path=story.path, source=platform, campaign=f"story-{story.id}"
            )
            if declared.get("links_open")
            else self.site_url
        )
        text = story_text(
            story,
            platform,
            link=link,
            max_hashtags=int(declared["max_hashtags"]),
            max_chars=int(declared["max_chars"]),
        )
        deck = self.cards.story_for(
            StoryRequest(
                day=self.now.date().isoformat(),
                story_id=story.id,
                slides=shown_slides(story, only_screens=declared.get("stories") == "screens"),
                brand=self.brand,
                site_url=self.site_url,
            )
        )
        if not deck.made:
            # 이야기의 근거는 실제 화면이다. 글만 올리면 보통의 광고가 된다.
            return StoryOutcome(
                platform, story, text, note=f"그림을 만들지 못했다 — {deck.reason}", trouble=True
            )
        if not publisher:
            return StoryOutcome(platform, story, text, note=f"그림 {len(deck.urls)}장")
        result = publisher.publish(text, images=deck.urls, replies=[])
        lost = self._record(platform, story, result) if result.posted else ""
        return StoryOutcome(platform, story, text, result, note=lost, trouble=bool(lost))

    def _last(self, platform: str) -> tuple[datetime | None, datetime | None]:
        """마지막 이야기와 마지막 공고 모음을 올린 때."""
        story = self._newest({"platform": platform, "kind": STORY_KIND})
        digest = self._newest({"platform": platform, "kind": {"$ne": STORY_KIND}})
        return story, digest

    def _newest(self, query: Mapping[str, Any]) -> datetime | None:
        found = self.database[POSTS_COLLECTION].find_one(query, sort=[("posted_at", -1)])
        return _aware(found["posted_at"]) if found else None

    def _told(self, platform: str) -> dict[str, datetime]:
        """이야기 이름 → 마지막으로 올린 때."""
        rows = self.database[POSTS_COLLECTION].find(
            {"platform": platform, "kind": STORY_KIND}, {"story_id": 1, "posted_at": 1}
        )
        told: dict[str, datetime] = {}
        for row in rows:
            at, name = _aware(row["posted_at"]), str(row["story_id"])
            told[name] = max(at, told.get(name, at))
        return told

    def _record(self, platform: str, story: Story, result: PublishResult) -> str:
        """원장에 남긴다. 남기지 못했으면 그 까닭.

        던지지 않는다. 글은 이미 바깥에 있고, 회차가 깨지면 재시도가 같은 글을 바로 또 올린다.
        """
        row = {
            "platform": platform,
            "kind": STORY_KIND,
            "story_id": story.id,
            # 원장은 플랫폼과 이 값의 짝이 겹치지 않게 지킨다. 겹친 재시도를 여기서 막는다.
            "item_id": f"story:{story.id}:{self.now.date().isoformat()}",
            "month": month_key(self.now.date()),
            "posted_at": self.now,
            "post_key": result.post_id or result.url,
            "post_id": result.post_id,
            "title": f"서비스 이야기 · {story.id}",
            "url": result.url,
        }
        try:
            self.database[POSTS_COLLECTION].insert_one(row)
        except Exception as error:  # noqa: BLE001 - 드라이버가 올리는 종류가 여럿이다
            return f"올렸지만 기록하지 못했다({type(error).__name__}) — 같은 이야기가 또 올라갈 수 있다"
        return ""


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)
