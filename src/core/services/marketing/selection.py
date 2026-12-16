"""그날 **무엇을 쓸 것인가** — 소재 세 자리를 고른다. 순수 로직.

역할/범위: 공고 목록을 받아 자리마다 한 건씩 고른다. 저장소도 모델도 부르지 않는다 —
읽어 오는 일은 `scripts/marketing/`이, 모델에게 묻는 일은 `pick_prompt()`가 만든 글을 받아
조립 지점이 한다.

## 왜 세 자리인가

한 자리만 두면 매일 같은 종류의 글이 나가고, 그러면 읽는 사람이 금세 지나친다. 셋은 서로 다른
질문에 답한다 — "오늘 새로 뭐가 있나", "뭐가 곧 끝나나", "그래서 뭘 보면 되나".

앞의 둘은 **기계가 정한다.** 기준이 날짜 하나라 모델을 부를 이유가 없고, 부르면 같은 입력에
다른 답이 나와 회차 간 비교가 흔들린다. 세 번째만 모델이 고른다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Final

#: 자리 이름. 선언(`marketing/selection.toml`)과 **같은 글자**를 써야 하고, 그것은 시험이 막는다.
FRESH: Final = "fresh"
CLOSING: Final = "closing"
CHOSEN: Final = "chosen"
SLOTS: Final = (FRESH, CLOSING, CHOSEN)


@dataclass(frozen=True)
class Item:
    """글로 쓸 공고 하나. 원장의 모양이 아니라 **이 자리가 쓰는 모양**이다."""

    item_id: str
    title: str
    summary: str
    link: str
    category: str
    #: 마감일. 상시 모집이거나 확인되지 않으면 None이다.
    deadline: date | None
    #: 이번 회차에 처음 들어온 것인가.
    is_new: bool
    #: 원천이 상시 모집이라고 밝혔는가. 마감일을 모르는 공고와 구분한다.
    always_open: bool = False


def _days_left(item: Item, today: date) -> int | None:
    return None if item.deadline is None else (item.deadline - today).days


def for_platform(items: Sequence[Item], prefers: Sequence[str]) -> list[Item]:
    """그 플랫폼 독자에게 맞는 것만 남긴다. 맞는 것이 없으면 **전부 돌려준다.**

    기계가 고르는 두 자리도 이것을 거친다. 거치지 않으면 "마감이 가장 가까운 것"이 곧
    "그 플랫폼과 아무 상관 없는 것"이 될 수 있다 — 실제로 시험 실행에서 대학생 대상 채널에
    고령자 주택 공고가 뽑혔다.

    맞는 것이 없을 때 비우지 않는 이유: 비우면 그날 그 플랫폼이 통째로 쉬고, 쉬었다는 사실이
    "오늘은 공고가 없었다"로 읽힌다. 덜 맞는 글이라도 내보내고 사람이 보는 편이 낫다.
    """
    if not prefers:
        return list(items)
    fitting = [one for one in items if one.category in set(prefers)]
    return fitting or list(items)


def pick_fresh(items: Sequence[Item], today: date) -> Item | None:
    """오늘 새로 들어온 것 중 **마감이 가장 늦게 남은 것**.

    가장 늦은 것을 고르는 이유: 새로 들어왔는데 곧 끝나는 것은 "마감이 다가오는 것" 자리가
    맡는다. 둘이 같은 공고를 집으면 하루에 같은 글이 두 번 나간다.
    """
    fresh = [one for one in items if one.is_new]
    if not fresh:
        return None
    # 마감이 없는 것(상시)을 가장 늦은 것으로 본다 — 실제로 시간이 가장 많이 남았다.
    return max(fresh, key=lambda one: (_days_left(one, today) is None, _days_left(one, today) or 0))


def pick_closing(
    items: Sequence[Item],
    today: date,
    *,
    min_days: int,
    max_days: int,
    used: Sequence[Item] = (),
) -> Item | None:
    """마감이 창 안에 드는 것 중 **가장 가까운 것**. 앞 자리가 쓴 것은 뺀다.

    하한을 두는 이유: 내일 끝나는 것을 알려 주면 읽는 사람이 손쓸 시간이 없다. 상한을 두는
    이유: 두 달 뒤 마감은 "다가온다"가 아니다.

    `used`가 여기 있는 이유: **앞의 두 자리가 같은 공고를 집지 않는다**는 것은 이 모듈이 지키는
    불변식이다. `pick_fresh`가 "마감이 가장 늦은 것"을 고르는 것만으로는 부족하다 — 후보가
    하나뿐인 날에는 둘이 같은 것을 집고, 그러면 **하루에 같은 글이 두 번 나간다.** 전에는 그
    가드가 조립 지점에만 있어서, 이 모듈의 시험은 "둘이 같은 것을 집지 않는다"를 단정하면서도
    후보를 둘 넣어 둔 덕에 통과했다(가드 없이도 초록이었다).
    """
    taken = {one.item_id for one in used}
    window = [
        one
        for one in items
        if one.item_id not in taken
        and (left := _days_left(one, today)) is not None
        and min_days <= left <= max_days
    ]
    if not window:
        return None
    return min(window, key=lambda one: _days_left(one, today) or 0)


def candidates_for_choice(
    items: Sequence[Item], used: Sequence[Item], *, prefers: Sequence[str]
) -> list[Item]:
    """모델이 고를 후보. 앞 자리가 쓴 것은 뺀다.

    선호 분야를 앞에 놓는다 — 모델에게 **순서로도** 힌트를 준다. 그래도 고르는 것은 모델이다.
    """
    taken = {one.item_id for one in used}
    rest = [one for one in items if one.item_id not in taken]
    rank = {name: index for index, name in enumerate(prefers)}
    return sorted(rest, key=lambda one: rank.get(one.category, len(rank)))


def pick_prompt(
    candidates: Sequence[Item], *, criteria: Sequence[str], platform: str, today: date
) -> str:
    """모델에게 줄 글. **기준은 선언이 소유한다** — 이 함수는 그것을 옮겨 적기만 한다.

    기준을 코드에 박지 않는 이유: 사람이 고치려면 코드를 고쳐야 하고, 그러면 문구 한 줄 바꾸는
    일이 배포가 된다.
    """
    lines = [
        f"오늘은 {today.isoformat()}이고, {platform}에 올릴 공고 하나를 고른다.",
        "",
        "아래 기준을 **위에서부터** 본다. 앞선 기준에서 갈리면 거기서 정한다.",
    ]
    lines += [f"{index}. {rule}" for index, rule in enumerate(criteria, start=1)]
    lines += ["", "후보:"]
    for one in candidates:
        left = _days_left(one, today)
        when = "상시" if left is None else f"{left}일 남음"
        lines.append(f"- [{one.item_id}] ({one.category}, {when}) {one.title} — {one.summary}")
    lines += [
        "",
        "고른 공고의 식별자 하나만 대괄호 없이 답한다. 다른 말을 덧붙이지 않는다.",
    ]
    return "\n".join(lines)


def item_by_id(items: Sequence[Item], item_id: str) -> Item | None:
    """모델이 답한 식별자를 공고로 바꾼다. 없는 것을 답했으면 None.

    없는 것을 **지어내도 통과시키지 않는다** — 통과시키면 그 자리가 조용히 비고, 비었다는
    사실조차 남지 않는다.
    """
    cleaned = item_id.strip().strip("[]").strip()
    for one in items:
        if one.item_id == cleaned:
            return one
    return None


def payload(item: Item) -> dict[str, Any]:
    """회차 기록에 남길 모양. 글 자체가 아니라 **무엇을 골랐는가**를 남긴다."""
    return {
        "item_id": item.item_id,
        "title": item.title,
        "category": item.category,
        "deadline": item.deadline.isoformat() if item.deadline else None,
        "link": item.link,
    }
