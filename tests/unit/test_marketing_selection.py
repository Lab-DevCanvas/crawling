"""소재 세 자리와 글 만들기의 계약.

이 파일이 고정하는 것 다섯이다.

- **앞의 두 자리는 같은 공고를 집지 않는다.** 집으면 하루에 같은 글이 두 번 나간다.
- **모델이 없는 것을 답하면 거절한다.** 통과시키면 그 자리가 조용히 비고, 비었다는 사실조차
  남지 않는다.
- **틀이 모르는 자리를 쓰면 거절한다.** 조용히 빈칸으로 두면 구멍 난 글이 그대로 올라간다.
- **상한을 넘으면 요약부터 줄인다.** 뒤에서 자르면 링크와 마감이 사라져 읽는 사람이 할 수 있는
  일이 없어진다.
- **선언과 코드가 같은 글자를 쓴다.** 자리 이름이 어긋나면 그 자리가 조용히 빠진다.
"""

from __future__ import annotations

import pathlib
import tomllib
from datetime import date

import pytest

from src.core.services.marketing.composing import (
    PLACEHOLDERS,
    TemplateError,
    clean_text,
    render,
)
from src.core.services.marketing.selection import (
    SLOTS,
    Item,
    candidates_for_choice,
    for_platform,
    item_by_id,
    pick_closing,
    pick_fresh,
    pick_prompt,
)

TODAY = date(2026, 12, 1)


def _item(item_id: str, *, days: int | None, new: bool = True, category: str = "contest") -> Item:
    return Item(
        item_id=item_id,
        title=f"{item_id} 공고",
        summary="요약",
        link=f"https://example.invalid/{item_id}",
        category=category,
        deadline=None if days is None else date.fromordinal(TODAY.toordinal() + days),
        is_new=new,
    )


# --- 자리 고르기 ---------------------------------------------------------------


def test_the_two_mechanical_slots_do_not_take_the_same_item():
    """집으면 하루에 같은 글이 두 번 나간다.

    **후보를 하나만 둔다.** 둘을 두면 날짜가 알아서 갈라 주므로, 가드가 없어도 이 시험이
    통과한다 — 실제로 그 상태였다.
    """
    items = [_item("only", days=5)]

    fresh = pick_fresh(items, TODAY)
    closing = pick_closing(items, TODAY, min_days=3, max_days=14, used=[fresh] if fresh else [])

    assert fresh is not None, "오늘 들어온 것이 하나뿐이면 그것을 집는다"
    assert closing is None, "앞 자리가 쓴 것 말고는 창에 아무것도 없다"


def test_the_closing_slot_still_takes_the_next_nearest_one():
    """앞 자리가 쓴 것만 빼고, 창 안에서 가장 가까운 것을 집는다."""
    items = [_item("fresh-one", days=12), _item("closing-one", days=5, new=False)]

    fresh = pick_fresh(items, TODAY)
    closing = pick_closing(items, TODAY, min_days=3, max_days=14, used=[fresh] if fresh else [])

    assert fresh is not None and closing is not None
    assert (fresh.item_id, closing.item_id) == ("fresh-one", "closing-one")


def test_an_always_open_item_counts_as_the_furthest_deadline():
    """상시 모집은 실제로 시간이 가장 많이 남았다."""
    items = [_item("always", days=None), _item("soon", days=10)]

    assert (pick_fresh(items, TODAY) or _item("x", days=0)).item_id == "always"


def test_an_always_open_item_is_never_closing():
    """끝나지 않는 것은 '다가온다'가 아니다."""
    assert pick_closing([_item("always", days=None)], TODAY, min_days=3, max_days=14) is None


def test_a_deadline_too_close_is_skipped():
    """내일 끝나는 것을 알려 주면 손쓸 시간이 없다."""
    assert pick_closing([_item("tomorrow", days=1)], TODAY, min_days=3, max_days=14) is None


def test_nothing_fresh_gives_nothing():
    assert pick_fresh([_item("old", days=5, new=False)], TODAY) is None


def test_the_chosen_slot_excludes_what_the_others_took():
    used = [_item("a", days=5)]
    items = [_item("a", days=5), _item("b", days=9)]

    assert [one.item_id for one in candidates_for_choice(items, used, prefers=())] == ["b"]


def test_preferred_categories_come_first():
    """모델에게 순서로도 힌트를 준다."""
    items = [_item("job-one", days=5, category="job"), _item("con", days=5, category="contest")]

    ordered = candidates_for_choice(items, [], prefers=["contest", "job"])
    assert [one.category for one in ordered] == ["contest", "job"]


def test_an_invented_identifier_is_refused():
    """통과시키면 그 자리가 조용히 비고, 비었다는 사실조차 남지 않는다."""
    items = [_item("real", days=5)]

    assert item_by_id(items, "지어낸것") is None
    assert (item_by_id(items, " [real] ") or _item("x", days=0)).item_id == "real"


def test_the_prompt_carries_the_declared_criteria():
    """기준은 선언이 소유한다 — 코드가 자기 기준을 들고 오면 선언을 고쳐도 안 바뀐다."""
    prompt = pick_prompt(
        [_item("a", days=5)],
        criteria=["대상이 넓은가", "혜택이 분명한가"],
        platform="x",
        today=TODAY,
    )

    assert "대상이 넓은가" in prompt
    assert "혜택이 분명한가" in prompt
    assert "[a]" in prompt, "모델이 식별자로 답해야 하므로 그 모양 그대로 들어가야 한다"


# --- 선언과 코드가 같은 글자를 쓰는가 ---------------------------------------------


def _declaration(name: str) -> dict:
    root = pathlib.Path(__file__).resolve().parents[2]
    return tomllib.loads((root / "marketing" / name).read_text(encoding="utf-8"))


def test_the_slot_names_match_the_declaration():
    """어긋나면 그 자리가 조용히 빠진다."""
    assert set(_declaration("selection.toml")["slots"]) == set(SLOTS)


def test_every_template_uses_only_known_placeholders():
    """틀에 모르는 자리가 있으면 구멍 난 글이 올라간다.

    **그 플랫폼의 실제 상한으로 돌린다.** 넉넉한 값으로 돌리면 틀이 상한을 넘겨 그 플랫폼의 글이
    한 편도 만들어지지 않는 상태에서도 통과한다 — 가장 좁은 곳이 280자다.
    """
    root = pathlib.Path(__file__).resolve().parents[2] / "marketing" / "templates"
    platforms = _declaration("platforms.toml")["platforms"]
    found = sorted(path.stem for path in root.glob("*.md"))

    assert found, "틀이 하나도 없다"
    for path in root.glob("*.md"):
        values = dict.fromkeys(PLACEHOLDERS, "값")
        render(
            path.read_text(encoding="utf-8"),
            values,
            max_chars=int(platforms[path.stem]["max_chars"]),
        )


def test_every_declared_platform_has_a_template():
    """선언에만 있고 틀이 없으면 그 플랫폼의 회차가 글 없이 끝난다."""
    root = pathlib.Path(__file__).resolve().parents[2] / "marketing" / "templates"
    declared = set(_declaration("platforms.toml")["platforms"])

    assert declared <= {path.stem for path in root.glob("*.md")}


# --- 글 만들기 -----------------------------------------------------------------


def test_an_unknown_placeholder_is_refused():
    with pytest.raises(TemplateError, match="모르는 자리"):
        render("{{ 없는자리 }}", {}, max_chars=100)


def test_a_missing_value_is_refused():
    """조용히 빈칸으로 두면 그 글이 그대로 올라간다."""
    with pytest.raises(TemplateError, match="값이 없는"):
        render("{{ title }} {{ link }}", {"title": "가"}, max_chars=100)


def test_the_summary_shrinks_before_the_link_does():
    """뒤에서 자르면 링크와 마감이 사라져 읽는 사람이 할 수 있는 일이 없어진다."""
    template = "{{ title }}\n{{ summary_line }}\n{{ link }}"
    values = {"title": "제목", "summary_line": "요" * 200, "link": "https://example.invalid/abc"}

    text = render(template, values, max_chars=80)

    assert len(text) <= 80
    assert "https://example.invalid/abc" in text
    assert "제목" in text


def test_a_template_whose_fixed_text_alone_overflows_is_refused():
    """더 줄일 수 있는 것이 링크뿐이면 그 글은 올려 봐야 쓸모가 없다."""
    with pytest.raises(TemplateError, match="고정 문구가 길다"):
        render("고" * 100 + "{{ title }}", {"title": "제목"}, max_chars=50)


def test_blank_values_do_not_leave_holes():
    """자리가 비면 빈 줄이 겹쳐 글에 구멍이 보인다."""
    text = render(
        "{{ title }}\n\n{{ summary_line }}\n\n{{ link }}",
        {"title": "제목", "summary_line": "", "link": "링크"},
        max_chars=100,
    )

    assert "\n\n\n" not in text


# --- 플랫폼 적합과 글 다듬기 -----------------------------------------------------


def test_only_fitting_categories_survive():
    """거치지 않으면 '마감이 가장 가까운 것'이 곧 '그 채널과 상관 없는 것'이 된다."""
    items = [_item("house", days=5, category="housing"), _item("con", days=5, category="contest")]

    fitting = for_platform(items, ["contest", "activity"])

    assert [one.item_id for one in fitting] == ["con"]


def test_nothing_fitting_falls_back_to_everything():
    """비우면 그날 그 플랫폼이 통째로 쉬고, 쉰 것이 '공고가 없었다'로 읽힌다."""
    items = [_item("house", days=5, category="housing")]

    assert [one.item_id for one in for_platform(items, ["contest"])] == ["house"]


def test_no_preference_keeps_everything():
    items = [_item("a", days=5), _item("b", days=6)]

    assert [one.item_id for one in for_platform(items, [])] == ["a", "b"]


def test_html_entities_do_not_reach_the_post():
    """그대로 올리면 그 기호가 글에 그대로 보인다 — 시험 실행에서 실제로 나왔다."""
    assert clean_text("취업&nbsp;준비의 START부터") == "취업 준비의 START부터"


def test_runs_of_whitespace_collapse():
    assert clean_text("줄바꿈\n\n여럿   과  탭\t섞임") == "줄바꿈 여럿 과 탭 섞임"


def test_cleaning_empty_text_is_safe():
    assert clean_text("") == ""
