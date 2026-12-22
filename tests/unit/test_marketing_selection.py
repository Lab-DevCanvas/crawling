"""모음 게시물의 선정과 글 만들기의 계약.

이 파일이 고정하는 것:

- **한 게시물에 여러 건을 분야별로 담는다.** 새 공고와 마감 임박이 한 게시물에 섞이고, 한
  분야가 게시물을 다 차지하지 않는다.
- **독자에게 쓸모없는 것은 싣지 않는다.** 내일 끝나는 공고, 석 달 뒤 마감인 공고, 모집이 아닌
  대외활동, 지역 한정을 받지 않는 분야의 지역 공고.
- **모자라면 쉰다.** 두세 건짜리는 모음이 아니다.
- **넘치면 공고 수를 줄인다.** 공고를 반쯤 잘라 내보내지 않는다.
- **틀이 모르는 자리를 쓰면 거절한다.** 조용히 빈칸으로 두면 구멍 난 글이 그대로 올라간다.
- **선언과 코드가 같은 글자를 쓴다.**
- **글마다 서비스 주소가 실린다.** 주소가 비거나 틀이 그 자리를 빠뜨리면 글을 만들지 않는다.
- **꼬리말은 플랫폼 상한까지만 싣고, 실린 분야의 말이 먼저 남는다.**
"""

from __future__ import annotations

import pathlib
import tomllib
from datetime import date, timedelta

import pytest

from src.core.services.marketing.composing import (
    PLACEHOLDERS,
    TemplateError,
    clean_text,
    render,
)
from src.core.services.marketing.digest_text import (
    CIRCLED,
    compose,
    fact,
    hashtags_for,
    labels_from,
    link_posts,
    shorten,
)
from src.core.services.marketing.selection import CLOSING, NEW, Item, Rules, grouped, pick

TODAY = date(2026, 12, 20)
SITE = "https://site.example.test"

ROOT = pathlib.Path(__file__).resolve().parents[2]

RULES = Rules(
    size=7,
    min_size=5,
    per_category=2,
    min_days=3,
    max_days=10,
    new_within_days=2,
    new_max_days=60,
    order=("contest", "activity", "job", "youth-policy"),
    activity_needs=("모집",),
    activity_drops=("모임",),
    local_ok=("youth-policy",),
)


def _item(
    item_id: str,
    *,
    days: int | None,
    new: bool = False,
    category: str = "contest",
    title: str = "",
    nationwide: bool | None = None,
) -> Item:
    return Item(
        item_id=item_id,
        title=title or f"{item_id} 모집",
        summary="요약",
        link=f"https://example.invalid/{item_id}",
        category=category,
        deadline=None if days is None else TODAY + timedelta(days=days),
        first_seen=TODAY if new else TODAY - timedelta(days=30),
        nationwide=nationwide,
    )


def _plenty() -> list[Item]:
    items = []
    for category in ("contest", "activity", "job", "youth-policy"):
        for index in range(3):
            items.append(_item(f"{category}-c{index}", days=4 + index, category=category))
            items.append(_item(f"{category}-n{index}", days=30, new=True, category=category))
    return items


def _declaration(name: str) -> dict:
    return tomllib.loads((ROOT / "marketing" / name).read_text(encoding="utf-8"))


# --- 고르기 ---------------------------------------------------------------------


def test_a_post_mixes_new_and_closing_items():
    picks = pick(_plenty(), TODAY, RULES)

    kinds = {entry.kind for entry in picks}
    assert len(picks) == RULES.size
    assert kinds == {NEW, CLOSING}


def test_one_category_does_not_take_the_whole_post():
    items = (
        [_item(f"c{index}", days=5) for index in range(10)]
        + [_item(f"j{index}", days=5, category="job") for index in range(10)]
        + [_item(f"a{index}", days=5, category="activity") for index in range(10)]
    )

    picks = pick(items, TODAY, RULES)

    per = {}
    for entry in picks:
        per[entry.item.category] = per.get(entry.item.category, 0) + 1
    assert max(per.values()) <= RULES.per_category


def test_the_post_is_grouped_in_the_declared_order():
    picks = pick(_plenty(), TODAY, RULES)

    order = [category for category, _ in grouped(picks)]
    assert order == [one for one in RULES.order if one in order]
    assert len(order) == len(set(order)), "같은 분야가 두 번 나뉘어 나왔다"


def test_too_few_items_make_no_post():
    """두세 건짜리는 모음이 아니다 — 그날은 쉰다."""
    assert pick([_item("a", days=5), _item("b", days=6)], TODAY, RULES) == []


def test_an_item_ending_too_soon_is_not_picked():
    items = _plenty() + [_item("tomorrow", days=1)]

    assert "tomorrow" not in {entry.item.item_id for entry in pick(items, TODAY, RULES)}


def test_a_new_item_ending_far_away_is_not_picked():
    """석 달 뒤 마감은 "오늘 챙길 공고"가 아니다."""
    items = _plenty() + [_item("far", days=120, new=True, category="scholarship")]

    assert "far" not in {entry.item.item_id for entry in pick(items, TODAY, RULES)}


def test_an_activity_that_is_not_a_recruitment_is_not_picked():
    items = _plenty() + [
        _item("knit", days=4, category="activity", title="뜨개질 모임"),
        _item("party", days=4, category="activity", title="연말 파티"),
    ]

    chosen = {entry.item.item_id for entry in pick(items, TODAY, RULES)}
    assert not chosen & {"knit", "party"}


def test_a_local_item_is_picked_only_where_local_items_are_accepted():
    items = _plenty() + [
        _item("local-contest", days=3, nationwide=False),
        _item("local-policy", days=3, category="youth-policy", nationwide=False),
    ]

    chosen = {entry.item.item_id for entry in pick(items, TODAY, RULES)}
    assert "local-contest" not in chosen


def test_the_declaration_has_every_rule():
    rules = Rules.from_declared(
        _declaration("digest.toml")["rules"], _declaration("digest.toml")["filters"]
    )

    assert rules.min_size <= rules.size <= len(CIRCLED)
    assert rules.min_days <= rules.max_days < rules.new_max_days


# --- 글 만들기 -------------------------------------------------------------------


def _labels():
    return labels_from(_declaration("digest.toml")["labels"])


def test_every_known_category_has_a_label():
    """빠지면 그 분야는 영문 이름 그대로 게시물에 찍힌다."""
    from src.core.services.refinement.categorization import CATEGORY_CHOICES, LEGACY_CATEGORIES

    assert set(CATEGORY_CHOICES) | set(LEGACY_CATEGORIES) <= set(_labels())


def test_a_post_that_overflows_drops_items_rather_than_cutting_one():
    picks = pick(_plenty(), TODAY, RULES)
    template = "{{ headline }}\n{{ sections }}\n{{ site_url }}"

    text, kept = compose(
        template,
        picks,
        today=TODAY,
        labels=_labels(),
        style="compact",
        brand="OP FINDER",
        audience="대학생",
        hashtags="",
        tagline="",
        site_url=SITE,
        max_chars=150,
        min_size=3,
    )

    assert len(text) <= 150
    assert 3 <= len(kept) < len(picks)
    for entry in kept:
        assert shorten(entry.item.title) in text, "실린 공고가 잘린 채로 나갔다"


def test_a_template_too_long_for_the_minimum_is_refused():
    picks = pick(_plenty(), TODAY, RULES)

    with pytest.raises(TemplateError):
        compose(
            "고" * 400 + "{{ sections }}{{ site_url }}",
            picks,
            today=TODAY,
            labels=_labels(),
            style="full",
            brand="",
            audience="",
            hashtags="",
            tagline="",
            site_url=SITE,
            max_chars=300,
            min_size=5,
        )


def test_every_template_fits_its_platform_with_a_full_post():
    """**그 플랫폼의 실제 상한과 실제 모양으로** 돌린다. 가장 좁은 곳(X)도 최소 건수가 들어가야 한다."""
    from src.core.services.marketing.composing import LENGTH_RULES

    platforms = _declaration("platforms.toml")["platforms"]
    picks = pick(_plenty(), TODAY, RULES)
    for name, declared in platforms.items():
        template = (ROOT / "marketing" / "templates" / f"{name}.md").read_text(encoding="utf-8")
        text, kept = compose(
            template,
            picks,
            today=TODAY,
            labels=_labels(),
            style=str(declared.get("style", "full")),
            brand="OP FINDER",
            audience="대학생·취준생",
            hashtags="#공모전 #대외활동",
            tagline="공모전·대외활동·채용·청년정책을 매일 모아 주는 서비스",
            site_url=SITE,
            max_chars=int(declared["max_chars"]),
            min_size=1 if name == "x" else RULES.min_size,
            measure=LENGTH_RULES[declared.get("length_rule", "characters")],
        )
        assert text and kept, name
        assert SITE in text, f"{name} 글에 서비스 주소가 없다"


def test_link_replies_stay_under_the_limit_and_say_what_they_are():
    picks = pick(_plenty(), TODAY, RULES)

    posts = link_posts(picks, max_chars=180, heading="🔗 원문 링크")

    assert len(posts) > 1
    assert all(len(post) <= 180 for post in posts)
    assert all(post.startswith("🔗 원문 링크") for post in posts)
    assert sum(post.count("https://") for post in posts) == len(picks)


def test_shortening_stops_at_a_word_boundary():
    assert shorten("2027 이마트 에브리데이사업부 인턴 모집", 20) == "2027 이마트 에브리데이사업부…"


def test_a_fact_loses_bullets_and_doubled_colons():
    assert fact("❍ 지원기간 : 7월") == "지원기간 : 7월"
    assert fact("1등: 각 부문 100만원 外") == "1등 각 부문 100만원 외"


def test_hashtags_do_not_repeat_and_keep_the_base():
    picks = pick(_plenty(), TODAY, RULES)

    tags = hashtags_for(
        picks,
        {"contest": "#공모전 #대학생", "job": "#채용 #대학생"},
        "#기본",
        base="#OPFINDER",
        limit=30,
    ).split()

    assert len(tags) == len(set(tags))
    assert "#OPFINDER" in tags


def test_hashtags_stop_at_the_cap_and_keep_each_field_first():
    """상한이 빠듯해도 **실린 분야를 가리키는 말**이 먼저 남는다(넓은 말·늘 붙는 말은 뒤로)."""
    picks = pick(_plenty(), TODAY, RULES)
    tails = {"contest": "#공모전 #대학생", "job": "#채용 #취업", "activity": "#대외활동 #대학생"}
    fields = [tails[c].split()[0] for c, _ in grouped(picks) if c in tails]

    tags = hashtags_for(picks, tails, "#기본", base="#OPFINDER", limit=len(fields)).split()

    assert tags == fields


def test_every_platform_declares_its_hashtag_cap():
    """Instagram은 다섯 개를 넘는 꼬리말을 받지 않는다. 상한이 빠진 플랫폼은 회차가 멈춘다."""
    platforms = _declaration("platforms.toml")["platforms"]

    for name, declared in platforms.items():
        assert int(declared["max_hashtags"]) >= 1, name
    assert int(platforms["instagram"]["max_hashtags"]) <= 5


# --- 서비스 주소 ----------------------------------------------------------------


def _compose_with(template: str, site_url: str = SITE):
    return compose(
        template,
        pick(_plenty(), TODAY, RULES),
        today=TODAY,
        labels=_labels(),
        style="compact",
        brand="OP FINDER",
        audience="대학생",
        hashtags="",
        tagline="소개",
        site_url=site_url,
        max_chars=5000,
        min_size=1,
    )


def test_a_template_without_the_site_link_is_refused():
    """틀에서 주소 자리를 지워도 글은 멀쩡해 보인다 — 그래서 만들지 않는다."""
    with pytest.raises(TemplateError, match="site_url"):
        _compose_with("{{ headline }}\n{{ sections }}")


@pytest.mark.parametrize("site_url", ["", "   ", "integrated.example"])
def test_an_empty_or_malformed_site_link_is_refused(site_url: str):
    with pytest.raises(TemplateError, match="MARKETING_SITE_URL"):
        _compose_with("{{ sections }}\n{{ site_url }}", site_url)


def test_the_site_link_comes_from_settings_with_the_service_as_default():
    from src.shared.config.settings import Settings

    assert Settings.model_fields["marketing_site_url"].default == (
        "https://integrated-information-portal.vercel.app"
    )


def test_the_brand_declares_what_the_service_is():
    """처음 본 사람이 이 계정이 무엇인지 알 수 있어야 한다 — 이름만으로는 모른다."""
    brand = _declaration("digest.toml")["brand"]

    assert brand["name"] and brand["tagline"].strip()


# --- 틀 -----------------------------------------------------------------------


def test_every_declared_platform_has_a_template():
    declared = set(_declaration("platforms.toml")["platforms"])

    assert declared <= {path.stem for path in (ROOT / "marketing" / "templates").glob("*.md")}


def test_an_unknown_placeholder_is_refused():
    with pytest.raises(TemplateError, match="모르는 자리"):
        render("{{ 없는자리 }}", {}, max_chars=100)


def test_a_missing_value_is_refused():
    with pytest.raises(TemplateError, match="값이 없는"):
        render("{{ headline }} {{ links }}", {"headline": "가"}, max_chars=100)


def test_every_template_uses_only_known_placeholders():
    for path in (ROOT / "marketing" / "templates").glob("*.md"):
        render(path.read_text(encoding="utf-8"), dict.fromkeys(PLACEHOLDERS, "값"), max_chars=5000)


def test_blank_values_do_not_leave_holes():
    text = render(
        "{{ headline }}\n\n{{ count_line }}\n\n{{ links }}",
        {"headline": "제목", "count_line": "", "links": "링크"},
        max_chars=100,
    )

    assert "\n\n\n" not in text


def test_html_entities_do_not_reach_the_post():
    assert clean_text("취업&nbsp;준비의 START부터") == "취업 준비의 START부터"


def test_runs_of_whitespace_collapse():
    assert clean_text("줄바꿈\n\n여럿   과  탭\t섞임") == "줄바꿈 여럿 과 탭 섞임"


def test_link_replies_respect_a_per_post_link_cap():
    """Threads는 주소가 다섯 개를 넘는 글을 거절한다 — 일곱 건이면 두 편으로 나뉘어야 한다."""
    picks = pick(_plenty(), TODAY, RULES)

    posts = link_posts(picks, max_chars=5000, heading="🔗 원문 링크", max_links=5)

    assert [post.count("https://") for post in posts] == [5, len(picks) - 5]
