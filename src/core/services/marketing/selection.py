"""그날 **무엇을 쓸 것인가** — 한 게시물에 담을 공고 여러 건을 고른다. 순수 로직.

역할/범위: 공고 목록을 받아 게시물 하나에 실을 공고를 고르고, 분야별로 묶는다. 저장소도
모델도 부르지 않는다 — 읽어 오는 일은 `scripts/marketing/`이 한다.

## 왜 한 게시물에 여러 건인가

한 건짜리 게시물은 읽는 사람이 저장할 이유가 없다. 사람이 운영하는 정보 계정은 "마감 임박
3건 + 새로 열린 4건"처럼 **묶어서** 올리고, 읽는 사람은 그것을 저장해 두고 다시 본다. 그래서
새로 들어온 공고와 마감이 다가오는 공고를 **한 게시물에** 담는다.

## 왜 기계가 고르는가

기준이 날짜·분야·대상의 넓이라 모델을 부를 이유가 없고, 부르면 같은 입력에 다른 답이 나와
무엇이 올라갈지 미리 말할 수 없다. 고르는 기준은 선언(`marketing/digest.toml`)이 소유한다.

## 고르는 순서

1. 후보를 두 갈래로 나눈다 — **마감 임박**(마감까지 `min_days`~`max_days`일)과 **새 공고**
   (최근 `new_within_days`일 안에 처음 수집됨, 마감까지 `min_days`일 이상 남음).
2. 갈래 안에서 순위를 매긴다: 전국 대상 → 혜택이 적힌 것 → 주최가 적힌 것 → (마감 임박은)
   마감이 가까운 것 / (새 공고는) 마감이 넉넉한 것.
3. 새 공고로 절반까지, 마감 임박으로 나머지를 채운다. 어느 쪽이든 분야를 돌아가며 한 건씩
   집고, 한 분야는 `per_category`건까지만 — 한 분야가 게시물을 다 차지하면 "분야별로 나눠
   보여 준다"가 성립하지 않는다. 한쪽 갈래가 모자라면 다른 쪽이 채운다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from functools import partial
from typing import Any, Final

#: 갈래 이름. 카드의 배지와 글의 표시가 이 값을 쓴다.
CLOSING: Final = "closing"
NEW: Final = "new"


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
    #: 처음 수집한 날. 모르면 None.
    first_seen: date | None = None
    #: 원천이 상시 모집이라고 밝혔는가. 마감일을 모르는 공고와 구분한다.
    always_open: bool = False
    #: 접수 시작일. 모르면 None.
    starts: date | None = None
    #: 주최·주관. 모르면 빈 글자.
    organization: str = ""
    #: 혜택 한 줄(원장에 적힌 것 그대로). 모르면 빈 글자.
    benefit: str = ""
    #: 대상(원장에 적힌 것 그대로). 모르면 빈 글자.
    target: str = ""
    #: 전국 대상인가. 지역이 적혀 있지 않으면 None.
    nationwide: bool | None = None
    #: 지역 한정 공고의 지역 이름(`서울`). 전국이거나 모르면 빈 글자.
    region: str = ""


@dataclass(frozen=True)
class Pick:
    """게시물에 실린 공고 하나와 그것이 실린 이유(갈래)."""

    item: Item
    kind: str

    def days_left(self, today: date) -> int | None:
        return None if self.item.deadline is None else (self.item.deadline - today).days


@dataclass(frozen=True)
class Rules:
    """고르는 규칙. 값은 선언이 소유한다."""

    size: int
    min_size: int
    per_category: int
    min_days: int
    max_days: int
    new_within_days: int
    #: 새 공고의 마감 상한(일). 이보다 멀면 싣지 않는다.
    new_max_days: int = 60
    #: 분야를 보여 줄 순서. 여기 없는 분야는 맨 뒤에 둔다.
    order: tuple[str, ...] = field(default_factory=tuple)
    #: 대외활동 제목에 있어야 하는 말과, 있으면 빼는 말.
    activity_needs: tuple[str, ...] = ()
    activity_drops: tuple[str, ...] = ()
    #: 지역 한정 공고를 받는 분야.
    local_ok: tuple[str, ...] = ()

    @classmethod
    def from_declared(
        cls, declared: dict[str, Any], filters: dict[str, Any] | None = None
    ) -> Rules:
        filters = filters or {}
        return cls(
            activity_needs=tuple(filters.get("activity_needs", ())),
            activity_drops=tuple(filters.get("activity_drops", ())),
            local_ok=tuple(filters.get("local_ok", ())),
            size=int(declared["size"]),
            min_size=int(declared["min_size"]),
            per_category=int(declared["per_category"]),
            min_days=int(declared["min_days"]),
            max_days=int(declared["max_days"]),
            new_within_days=int(declared["new_within_days"]),
            new_max_days=int(declared.get("new_max_days", 60)),
            order=tuple(str(name) for name in declared.get("order", ())),
        )


def _days_left(item: Item, today: date) -> int | None:
    return None if item.deadline is None else (item.deadline - today).days


def fits(item: Item, rules: Rules) -> bool:
    """독자에게 쓸모 있는 공고인가. 선언의 `[filters]`가 기준을 소유한다."""
    if item.nationwide is False and item.category not in rules.local_ok:
        return False
    if item.category == "activity":
        if any(word in item.title for word in rules.activity_drops):
            return False
        if rules.activity_needs and not any(word in item.title for word in rules.activity_needs):
            return False
    return True


def kind_of(item: Item, today: date, rules: Rules) -> str | None:
    """갈래. 어느 쪽에도 들지 않으면 None.

    마감이 `min_days`보다 가까운 것은 어느 갈래에도 넣지 않는다 — 내일 끝나는 공고를 알려 주면
    읽는 사람이 손쓸 시간이 없다.
    """
    if not fits(item, rules):
        return None
    left = _days_left(item, today)
    if left is not None and left < rules.min_days:
        return None
    if left is not None and left <= rules.max_days:
        return CLOSING
    if left is not None and left > rules.new_max_days:
        return None
    if item.first_seen is not None and (today - item.first_seen).days < rules.new_within_days:
        return NEW
    return None


def _rank(item: Item, kind: str, today: date) -> tuple[Any, ...]:
    """작을수록 앞. 갈래 안의 순서."""
    left = _days_left(item, today)
    # 지역이 적히지 않은 공고는 전국 대상과 같이 본다 — 대부분 지역 제한이 없는 공모전이다.
    local = item.nationwide is False
    timing = (left if left is not None else 10_000) if kind == CLOSING else -(left or 10_000)
    return (local, not item.benefit, not item.organization, timing, item.item_id)


def pick(items: Sequence[Item], today: date, rules: Rules) -> list[Pick]:
    """게시물 하나에 실을 공고들. `min_size`건이 안 되면 **빈 목록** — 그날은 쉬는 편이 낫다.

    반환 순서가 곧 게시물의 순서다: 분야를 `rules.order` 순으로 묶고, 묶음 안에서는 마감
    임박을 먼저, 그다음 새 공고를 둔다.
    """
    pools: dict[str, list[Item]] = {CLOSING: [], NEW: []}
    for one in items:
        kind = kind_of(one, today, rules)
        if kind is not None:
            pools[kind].append(one)
    for kind, pool in pools.items():
        pool.sort(key=partial(_rank, kind=kind, today=today))

    rank = {name: index for index, name in enumerate(rules.order)}
    categories = sorted(
        {one.category for pool in pools.values() for one in pool},
        key=lambda name: (rank.get(name, len(rank)), name),
    )

    chosen: list[Pick] = []
    taken: set[str] = set()
    per: dict[str, int] = {}

    def fill(kinds: tuple[str, ...], until: int) -> None:
        """분야를 돌아가며 한 건씩, `until`건이 될 때까지. 한 분야는 `per_category`건까지."""
        progress = True
        while len(chosen) < until and progress:
            progress = False
            for category in categories:
                if len(chosen) >= until or per.get(category, 0) >= rules.per_category:
                    continue
                found = next(
                    (
                        (one, kind)
                        for kind in kinds
                        for one in pools[kind]
                        if one.category == category and one.item_id not in taken
                    ),
                    None,
                )
                if found is None:
                    continue
                one, kind = found
                chosen.append(Pick(item=one, kind=kind))
                taken.add(one.item_id)
                per[category] = per.get(category, 0) + 1
                progress = True

    # 새 공고를 먼저 절반까지, 그다음 마감 임박. 새 공고는 마감 임박보다 훨씬 적어서(하루 수십 건
    # 대 수백 건), 마감 임박이 먼저 분야별 몫을 채우면 새 공고가 들어갈 자리가 남지 않는다.
    fill((NEW,), rules.size // 2)
    fill((CLOSING,), rules.size)
    fill((NEW, CLOSING), rules.size)
    if len(chosen) < rules.min_size:
        return []

    def place(entry: Pick) -> tuple[Any, ...]:
        left = entry.days_left(today)
        return (
            rank.get(entry.item.category, len(rank)),
            entry.item.category,
            entry.kind != CLOSING,
            left if left is not None else 10_000,
        )

    return sorted(chosen, key=place)


def grouped(picks: Sequence[Pick]) -> list[tuple[str, list[Pick]]]:
    """분야별 묶음. `pick()`이 돌려준 순서를 그대로 지킨다."""
    groups: list[tuple[str, list[Pick]]] = []
    for entry in picks:
        if groups and groups[-1][0] == entry.item.category:
            groups[-1][1].append(entry)
        else:
            groups.append((entry.item.category, [entry]))
    return groups


def payload(item: Item) -> dict[str, Any]:
    """회차 기록에 남길 모양. 글 자체가 아니라 **무엇을 골랐는가**를 남긴다."""
    return {
        "item_id": item.item_id,
        "title": item.title,
        "category": item.category,
        "deadline": item.deadline.isoformat() if item.deadline else None,
        "link": item.link,
    }
