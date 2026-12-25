"""마케팅 회차 진입점 — **그날의 공고로 플랫폼별 글을 만들어 올린다.**

실행:
    python scripts/marketing/run_round.py --dry-run     # 올리지 않고 만들기만
    python scripts/marketing/run_round.py               # 준비된 플랫폼에 올린다
    python scripts/marketing/run_round.py --platform x  # 한 곳만

로직: 소재 선정은 `src/core/services/marketing/selection.py`, 글 만들기는 같은 폴더의
`composing.py`, 올리는 일은 `src/infra/marketing/publishers.py`. 이 파일은 **조립**만 한다.

## 왜 올리지 못해도 종료 코드가 0인가

올라가는 곳이 **아직 하나도 없는 것이 지금의 정상**이다. 플랫폼은 **키가 비밀값 저장소에
들어온 순간** 켜지고(`has_credentials()`), 그전에는 글만 만들어 알림으로 보낸다. 그것을 실패로
끝내면 회차가 매일 빨간불이 되고, 그 빨간불은 한 달 안에 아무도 보지 않게 된다.

## 켜는 일은 키를 넣는 것 하나다

예전에는 선언의 `publish_ready`를 사람이 참으로 바꾸고 **배포까지 해야** 켜졌다. 선언은 이미지에
실려 가므로 그 한 줄이 배포를 요구했고, "키만 넣으면 된다"가 사실이 아니었다. 지금은 키 유무가
스위치다 — 심사를 기다리는 플랫폼은 선언의 `blocked_by`가 사람에게 알려 주되, **켜고 끄지는
않는다**(심사가 끝났는지는 코드가 알 수 없고, 키를 넣는 사람은 안다).

전체를 막는 브레이크는 하나 남아 있다 — `MARKETING_DRY_RUN`. 그 값도 비밀값 저장소에서 읽으므로
켜는 일 역시 배포가 아니다.

0이 아닌 코드로 끝나는 것은 **회차가 제 일을 못했을 때**다 — 소재를 하나도 찾지 못했거나,
글을 한 편도 만들지 못했을 때. 그때는 손댈 곳이 있다.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import pathlib
import re
import sys
import tomllib
import traceback
import urllib.parse
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from scripts.console import force_utf8_output  # noqa: E402
from scripts.env_file import load_env_file  # noqa: E402  (아래에서 다시 적지 않는다)
from scripts.marketing.story_round import STORY_KIND, StoryRound  # noqa: E402
from scripts.orchestration import (  # noqa: E402
    error_events,
    links,
    marketing,
    notifications,
    repair_events,
    trace,
)
from scripts.orchestration.diagnostics import NEWLINE, redact  # noqa: E402
from src.core.ports.marketing_card import DeckRequest, Slide  # noqa: E402
from src.core.ports.marketing_journal import SKIPPED, PlatformEntry  # noqa: E402
from src.core.ports.marketing_publisher import PublishResult  # noqa: E402
from src.core.services.marketing.composing import (  # noqa: E402
    LENGTH_RULES,
    TemplateError,
    clean_text,
)
from src.core.services.marketing.digest_text import (  # noqa: E402
    EVERYONE,
    KIND_NOT_TARGET,
    Label,
    compose,
    count_line,
    d_day,
    fact,
    hashtags_for,
    label_of,
    labels_from,
    link_posts,
    long_date,
    short_date,
    shown_title,
)
from src.core.services.marketing.journal import entry_for, round_entry  # noqa: E402
from src.core.services.marketing.limits import (  # noqa: E402
    POSTS_COLLECTION,
    cap_of,
    cap_reason,
    month_key,
)
from src.core.services.marketing.selection import (  # noqa: E402
    Item,
    Pick,
    Rules,
    grouped,
    pick,
)
from src.core.services.marketing.stories import (  # noqa: E402
    rules_from,
    stories_from,
    tracked_link,
)
from src.core.services.refinement.value_normalization import REGION_NAMES  # noqa: E402
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.marketing.cards import cards_from  # noqa: E402
from src.infra.marketing.notion_journal import journal_from  # noqa: E402
from src.infra.marketing.publishers import (  # noqa: E402
    InstagramPublisher,
    LinkedInPublisher,
    ThreadsPublisher,
    XPublisher,
)
from src.infra.marketing.story_cards import story_cards_from  # noqa: E402
from src.shared.config.settings import get_settings  # noqa: E402
from src.shared.observability.logging_setup import configure_logging  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
MARKETING = ROOT / "marketing"


def _declaration(name: str) -> dict[str, Any]:
    return tomllib.loads((MARKETING / name).read_text(encoding="utf-8"))


#: 청년 독자에게 맞지 않는 대상. 이것만 적힌 공고는 싣지 않는다.
_NOT_FOR_READERS: Final = frozenset({"청소년", "초등학생", "중학생", "고등학생", "어린이", "노인"})
#: 제목에 섞여 오는 그림 문자. 게시물의 표시(🔥·🆕)와 겹치고, 카드 글꼴에는 없다.
_EMOJI: Final = re.compile("[\U0001f000-\U0001faff\u2600-\u27bf\u2b00-\u2bff\ufe0f\u200d]")
#: 혜택 칸에 넣지 않는 혜택 종류.
_NOT_A_BENEFIT: Final = frozenset({"지원내용"})
#: 혜택이라고 적혀 와도 읽는 사람에게 아무것도 알려 주지 않는 값. 칸을 비운다.
_EMPTY_BENEFITS: Final = frozenset({"기타", "없음", "-", "미정", "추후 공지", "추후공지"})
#: 대상 글자 앞에 붙어 오는 머리말. 칸 이름(`대상`)과 겹친다.
_TARGET_PREFIXES: Final = ("경력 조건:", "자격:")


def _day(value: Any) -> date | None:
    text = str(value or "")[:10]
    try:
        return date.fromisoformat(text) if len(text) == 10 else None
    except ValueError:
        return None


#: 목록 화면의 상태를 담은 주소 인자. 공고를 가리키는 데 필요 없고 주소만 길게 만든다.
_LISTING_PARAMS: Final = frozenset({"page", "sortname", "sortorder"})


def _tidy_link(link: str) -> str:
    """원문 주소에서 목록 화면의 인자와 빈 인자를 뺀다. 공고를 가리키는 인자는 그대로 둔다."""
    parts = urllib.parse.urlsplit(link)
    if not parts.query:
        return link
    kept = [
        (key, value)
        for key, value in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
        if value and key not in _LISTING_PARAMS
    ]
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(kept)))


def _item_from(raw: dict[str, Any], *, today: date) -> Item | None:
    """원장 문서 하나를 글로 쓸 모양으로. 쓸 수 없는 것이면 None.

    빼는 것: 마감이 지난 것, 제목이나 주소가 없는 것, 대상이 청소년·어린이 같은 **우리 독자가
    아닌** 사람뿐인 것.
    """
    deadline = _day(raw.get("period_end"))
    if raw.get("period_status") == "expired" or (deadline is not None and deadline < today):
        return None
    title = " ".join(_EMOJI.sub("", clean_text(str(raw.get("title") or ""))).split())
    link = _tidy_link(str(raw.get("detail_url") or "").strip())
    if not title or not link:
        return None
    rule = raw.get("eligibility_rule") or {}
    checks = [clean_text(str(one)) for one in (rule.get("manual_checks") or []) if one]
    for prefix in _TARGET_PREFIXES:
        checks = [one.removeprefix(prefix).strip() for one in checks]
    if checks and all(one in _NOT_FOR_READERS for one in checks):
        return None
    organization = raw.get("organization") or {}
    name = organization.get("name") if isinstance(organization, dict) else organization
    # "지원내용"은 혜택 한 줄이 아니라 사업 설명 전문이다(청년센터). 칸에 넣으면 설명의 첫 토막이
    # 혜택처럼 찍힌다.
    benefits = [
        one
        for one in (raw.get("benefits") or [])
        if isinstance(one, dict) and one.get("type") not in _NOT_A_BENEFIT
    ]
    benefit = next(
        (
            str(one["amount"]).strip()
            for one in benefits
            if one.get("amount") and str(one["amount"]).strip() not in _EMPTY_BENEFITS
        ),
        "",
    )
    regions = raw.get("regions") or []
    first = raw.get("first_collected_at")
    return Item(
        item_id=str(raw.get("opportunity_id") or raw.get("_id")),
        title=title,
        summary=clean_text(str(raw.get("summary") or "")),
        link=link,
        category=str(raw.get("category") or "").strip(),
        deadline=deadline,
        first_seen=first.date() if isinstance(first, datetime) else _day(first),
        always_open=raw.get("period_status") == "always_open",
        starts=_day(raw.get("period_start")),
        organization=clean_text(str(name or "")),
        benefit=clean_text(benefit),
        target=", ".join(one for one in checks if one not in ("대상 제한 없음", "제한없음"))
        or ("누구나" if checks else ""),
        nationwide=None if not regions else "NATIONWIDE" in regions,
        region=""
        if not regions or "NATIONWIDE" in regions
        else "·".join(REGION_NAMES.get(code, code) for code in regions[:2]),
    )


def _items(database: Any, *, today: date, rules: Rules) -> list[Item]:
    """원장에서 이번 회차가 볼 공고를 읽는다 — **마감 임박**이거나 **새로 들어온** 것만.

    조건을 원장에 묻는 이유: 예전에는 "최근에 본 600건"을 읽었는데, 그러면 마지막에 돈 소스
    (청년센터 1,900건)가 창을 다 채워 다른 분야가 후보에 오르지 못했다 — 실제로 며칠 동안 지역
    청년정책만 올라갔다.
    """
    since = datetime.combine(
        today - timedelta(days=rules.new_within_days), datetime.min.time(), tzinfo=UTC
    )
    query = {
        "merged_into": {"$in": [None, ""]},
        "$or": [
            {
                "period_end": {
                    "$gte": (today + timedelta(days=rules.min_days)).isoformat(),
                    "$lte": (today + timedelta(days=rules.max_days)).isoformat(),
                }
            },
            {"first_collected_at": {"$gte": since}},
        ],
    }
    fields = (
        "opportunity_id title summary detail_url category period_start period_end period_status "
        "first_collected_at organization benefits regions eligibility_rule"
    ).split()
    found = (
        _item_from(raw, today=today)
        for raw in database["common_activities"].find(query, {name: 1 for name in fields})
    )
    return [one for one in found if one is not None]


def _undeclared(asked: Sequence[str], declared: dict[str, Any]) -> str:
    """부른 플랫폼이 선언에 없으면 그 사유. 모두 있으면 빈 문자열.

    고칠 곳이 코드가 아니라 **선언이거나 회차에 넘긴 값**이라, 다른 실패와 종료 코드를 가른다.
    """
    unknown = [name for name in asked if name not in declared]
    if unknown:
        return (
            f"선언에 없는 플랫폼을 불렀다: {', '.join(unknown)} — 고칠 곳은 "
            f"`marketing/platforms.toml`이거나 회차에 넘긴 값이다"
        )
    return ""


def _unpaired(declared: dict[str, Any], built: dict[str, Any]) -> str:
    """선언과 구현의 짝이 어긋났으면 그 사유. 맞으면 빈 문자열.

    왜 회차 **시작 전에** 보는가: 선언에 플랫폼을 더하고 구현을 더하지 않으면, 그 플랫폼을
    켠 날 글을 만든 **뒤에** `KeyError`로 죽는다. 그러면 그 플랫폼 뒤의 플랫폼들은 아예 돌지
    않고 알림도 가지 않는다 — 앞의 플랫폼들에는 이미 글이 올라간 채다. 틀을 빠뜨리는 쪽은
    시험이 막는데(`test_every_declared_platform_has_a_template`) 구현을 빠뜨리는 쪽은 아무도
    막지 않던 비대칭이었다.
    """
    missing = [name for name in declared if name not in built]
    if missing:
        return (
            f"선언에 있으나 올리는 구현이 없는 플랫폼: {', '.join(sorted(missing))} — "
            f"`src/infra/marketing/publishers.py`와 `_publishers()`에 짝을 더할 것"
        )
    return ""


def _posted_this_month(database: Any, platform: str, *, today: date) -> int:
    """이번 달에 그 플랫폼으로 **실제로 나간** 편수.

    한 편에 공고가 여러 건 실리므로 기록 줄이 아니라 **편**(`post_key`)을 센다. 편 열쇠가 없는
    옛 기록은 한 줄이 한 편이었다.

    읽지 못하면 **그대로 올린다**(0으로 깎지 않는다). 0으로 읽으면 "아직 안 올렸다"가 되어
    상한을 넘겨 올리게 되고, 그 글은 되돌릴 수 없다. 그 실패를 받아 "올리지 않는다"로 바꾸는
    일은 **부르는 쪽**이 한다.
    """
    month = {"platform": platform, "month": month_key(today)}
    keyed = database[POSTS_COLLECTION].distinct(
        "post_key", {**month, "post_key": {"$exists": True}}
    )
    single = database[POSTS_COLLECTION].count_documents({**month, "post_key": {"$exists": False}})
    return len(keyed) + int(single)


def _posted_today(database: Any, platform: str, *, today: date) -> bool:
    """그 플랫폼에 **오늘 이미 올렸는가.** 하루 한 편이 약속이다.

    수집은 하루 두 번 돌고 발행은 거기에 매달려 있다. 낮 회차가 올렸으면 저녁 회차는 쉬고,
    낮 회차가 실패했으면 저녁 회차가 다시 해 본다 — 날짜 하나로 둘이 갈린다.

    모음 한 편(`post_key`가 있는 기록)만 센다. 공고 한 건짜리 예전 게시물과 서비스 이야기는 그날의
    모음이 아니다.
    """
    start = datetime.combine(today, datetime.min.time(), tzinfo=UTC)
    return (
        database[POSTS_COLLECTION].count_documents(
            {
                "platform": platform,
                "posted_at": {"$gte": start},
                "post_key": {"$exists": True},
                "kind": {"$ne": STORY_KIND},
            },
            limit=1,
        )
        > 0
    )


def _already_posted(database: Any, platform: str) -> set[str]:
    """그 플랫폼으로 **이미 올라간** 소재의 식별자들.

    ## 왜 이것이 필요한가

    원장에는 `item_id`가 처음부터 들어 있었는데 **읽는 쪽이 달 셈뿐이었다.** 그래서 같은
    공고가 두 번 올라갔다:

    - 수집은 하루 두 번 돈다(`0 3,9`). 발행은 그 회차에 매달려 있으므로 **하루 두 번** 깨어나고,
      고르는 규칙은 결정적이다 — 아침에 고른 것을 저녁에 다시 고른다.
    - n8n이 재시도의 주인이다(`maxTries: 3`). 회차가 중간에 깨지면 **이미 올라간 플랫폼까지**
      다시 돈다.

    둘 다 조용하다. 올라간 글은 되돌릴 수 없고, 같은 공고를 두 번 올리는 계정은 사람이 보기에
    고장이 아니라 **스팸**이다.

    달이 아니라 전체를 보는 이유: 같은 공고를 다음 달에 다시 올릴 이유가 없다.
    """
    rows = database[POSTS_COLLECTION].find({"platform": platform}, {"item_id": 1})
    return {str(row.get("item_id", "")) for row in rows if row.get("item_id")}


def _record_post(
    database: Any, result: PublishResult, picks: Sequence[Pick], *, today: date
) -> None:
    """올라간 글을 원장에 남긴다 — **실린 공고마다 한 줄**, 한 편은 같은 `post_key`로 묶는다.

    공고마다 남기는 이유: "이미 올린 공고"를 공고 단위로 막아야 다음 날 같은 공고가 다시 실리지
    않는다(`uniq_platform_item` 인덱스가 원장 쪽에서 한 번 더 막는다).

    남기지 못해도 **회차를 깨뜨리지 않는다.** 글은 이미 바깥에 올라갔다. 그 뒤에 예외로 죽으면
    나머지 플랫폼이 돌지 못하고 알림도 가지 않아, 올라간 사실이 어디에도 남지 않는다.
    """
    now = datetime.now(UTC)
    key = result.post_id or result.url or now.isoformat()
    rows = [
        {
            "platform": result.platform,
            "month": month_key(today),
            "posted_at": now,
            "post_key": key,
            "post_id": result.post_id,
            "item_id": entry.item.item_id,
            "title": entry.item.title,
            "url": result.url,
        }
        for entry in picks
    ]
    try:
        database[POSTS_COLLECTION].insert_many(rows, ordered=False)
    except Exception as error:  # noqa: BLE001
        print(
            f"[marketing] 올린 글을 기록하지 못했다({type(error).__name__}) — 중복 방지와 상한 계수가 늦는다"
        )


def _publishers(settings: Any) -> dict[str, Any]:
    """플랫폼 이름 → 올리는 구현. **조립은 여기서만 한다.**"""
    return {
        "threads": ThreadsPublisher(
            access_token=settings.marketing_threads_access_token,
            user_id=settings.marketing_threads_user_id,
        ),
        "instagram": InstagramPublisher(
            access_token=settings.marketing_instagram_access_token,
            account_id=settings.marketing_instagram_account_id,
        ),
        "linkedin": LinkedInPublisher(
            access_token=settings.marketing_linkedin_access_token,
            author_urn=settings.marketing_linkedin_author_urn,
        ),
        "x": XPublisher(
            api_key=settings.marketing_x_api_key,
            api_secret=settings.marketing_x_api_secret,
            access_token=settings.marketing_x_access_token,
            access_secret=settings.marketing_x_access_secret,
        ),
    }


def _period_text(entry: Pick) -> str:
    item = entry.item
    if item.deadline is None:
        return "상시 모집" if item.always_open else "원문에서 확인"
    if item.starts is not None and item.starts < item.deadline:
        return f"{short_date(item.starts)} ~ {short_date(item.deadline)}"
    return f"~ {short_date(item.deadline)}"


def _deck_request(
    picks: Sequence[Pick],
    *,
    today: date,
    labels: dict[str, Label],
    digest: dict[str, Any],
    site_url: str,
) -> DeckRequest:
    """고른 공고들을 카드뉴스 요청으로. 장의 순서는 글의 번호와 같다.

    서비스 주소와 한 줄 소개를 함께 싣는다 — 마무리 장과 공고 장 바닥이 그것을 그린다.
    """
    categories = tuple(
        (label_of(category, labels).name, label_of(category, labels).color, len(entries))
        for category, entries in grouped(picks)
    )
    slides = tuple(
        Slide(
            category=label_of(entry.item.category, labels).name,
            color=label_of(entry.item.category, labels).color,
            kind=entry.kind,
            d_day=d_day(entry, today),
            title=shown_title(entry.item),
            organization=(
                fact(entry.item.organization)
                if entry.item.organization and entry.item.organization not in entry.item.title
                else ""
            ),
            target=fact(entry.item.target) if entry.item.target not in ("", EVERYONE) else "",
            benefit=fact(entry.item.benefit) if entry.item.benefit else "",
            period=_period_text(entry),
            region=entry.item.region,
            target_is_kind=entry.item.category in KIND_NOT_TARGET,
            deadline=(
                long_date(entry.item.deadline)
                if entry.item.deadline
                else ("상시 모집" if entry.item.always_open else "원문에서 확인")
            ),
        )
        for entry in picks
    )
    return DeckRequest(
        day=today.isoformat(),
        date_text=long_date(today),
        audience=str(digest["brand"]["audience"]),
        count_text=count_line(picks),
        categories=categories,
        slides=slides,
        key=",".join(entry.item.item_id for entry in picks),
        brand=str(digest["brand"]["name"]),
        tagline=str(digest["brand"]["tagline"]),
        site_url=site_url,
    )


def _why(error: Exception) -> str:
    """예외의 종류와 응답 번호. 본문을 싣지 않는 이유: 요청 내용이 섞여 들어올 수 있다."""
    code = getattr(error, "code", None)
    return f"{type(error).__name__} {code}" if isinstance(code, int) else type(error).__name__


#: 회차가 끝났다고 남기는 쪽지. 침묵 감시가 이 파일을 읽는다.
#:
#: 왜 파일인가: n8n이 회차를 돌리고 재시도까지 맡으므로, Airflow는 "보냈다"까지만 안다. 발행이
#: 아예 돌지 못한 경우(컨테이너가 안 떴다, 웹훅이 안 왔다) 코드가 돌지 않았으니 코드는 말할 수
#: 없다. 그 침묵을 깨려면 **돌았다는 흔적**이 기계에 남아야 하고, 감시는 그 흔적의 부재를 본다.
#: 쪽지의 **자리와 이름**을 한 곳이 소유한다(`scripts/orchestration/marketing.py`) — 쓰는 쪽과 읽는
#: 쪽이 각자 적으면 한쪽만 고쳐지고, 그 어긋남은 매일 울리는 거짓 침묵으로만 드러난다.
RECEIPT = pathlib.Path(marketing.MARKETING_STATE_CONTAINER) / marketing.RECEIPT_NAME


def _as_event(error: Exception | None) -> dict[str, object] | None:
    """회차를 멈춘 예외를 자동 수정 이벤트의 모양으로. 문구에 든 비밀값은 가린다."""
    if error is None:
        return None
    event = repair_events.from_exception(error)
    return {**event, "message": redact(str(event["message"]))}


def _leave_receipt(
    *,
    posted: int,
    failed: int,
    today: date,
    status: str,
    airflow_run_id: str = "",
    problems: Sequence[str] = (),
    error: Exception | None = None,
) -> None:
    """돌았다는 흔적을 남긴다. 남기지 못해도 **회차를 실패시키지 않는다.**

    쪽지를 못 남겼다고 올라간 글을 되돌릴 수는 없다. 그 실패는 감시가 "침묵"으로 읽어 한 번
    더 알릴 뿐이고, 그쪽이 회차를 깨뜨리는 것보다 싸다.

    ## 왜 모든 출구에서 남기는가

    전에는 끝까지 간 한 길에서만 남겼다. 그래서 **수집이 밀려 쓸 공고가 없던 날**(실제로 있던
    날이다) 회차는 이유를 알고 종료했는데, 쪽지가 없으니 다음 아침 감시는 "아예 돌지 못했다"고
    알렸다 — 돌았고, 이유도 알고 있었다. 그 거짓은 사람을 n8n 쪽으로 보낸다.

    ## 왜 `status`를 적는가

    `posted: 0`은 두 가지다 — 올릴 것이 없었거나, 브레이크가 걸려 있거나. 감시가 그 둘을
    가르지 못하면 "정상인데 아무것도 올라가지 않는 상태"가 영원히 초록으로 남는다.
    """
    # 연속으로 0건인 회차를 **쪽지가 센다.** 감시는 날짜를 거슬러 볼 수 없으므로(쪽지 한 장이
    # 전부다), 세는 일을 쓰는 쪽이 한다.
    #
    # 이것이 없으면 "정상인데 한 편도 올라가지 않는 상태"가 영원히 초록이다 — 브레이크가
    # 걸려 있거나 키가 하나도 없거나 쓸 공고가 없는 날들이 그렇게 보인다. 하루 0건은 흔하고,
    # 그것까지 알리면 알림이 매일 울려 아무도 읽지 않는다. 그래서 **이어질 때만** 센다.
    # ## 왜 지난 회차들의 시각을 함께 남기는가
    #
    # 쪽지 한 장에 **마지막 시각만** 적던 동안, 감시는 "지금 그 시각이 얼마나 오래됐나"만 볼
    # 수 있었다. 그런데 발행은 하루 두 번 돈다 — 아침 회차가 깨져도 저녁 회차가 쪽지를 새로
    # 써서 시각이 젊어지고, 감시는 조용하다. **고장이 통째로 묻힌다.**
    #
    # 그래서 최근 회차들의 시각을 함께 둔다. 그러면 감시가 "지난 하루에 **몇 회차**가
    # 보고했나"를 셀 수 있다 — 간격을 재지 않는 이유는 수집이 `0 3,9`로 돌아 간격이 6시간과
    # 18시간으로 고르지 않기 때문이다. 간격에 상한을 두면 매일 거짓으로 울린다.
    before: dict[str, object] = {}
    try:
        loaded = json.loads(RECEIPT.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        loaded = None
    if isinstance(loaded, dict):
        before = loaded

    quiet = 0
    if posted == 0:
        counted = before.get("quiet_rounds", 0)
        quiet = counted if isinstance(counted, int) else 0
        quiet += 1

    now = datetime.now(UTC)
    kept = before.get("recent_finishes")
    history = [str(one) for one in kept if isinstance(one, str)] if isinstance(kept, list) else []
    # 가장 최근이 앞. 하루치를 세려면 하루에 도는 회차 수보다 넉넉히 많아야 하고, 끝없이
    # 늘어나면 쪽지가 커진다.
    history = [now.isoformat(), *history][:RECENT_FINISHES_KEPT]

    try:
        RECEIPT.parent.mkdir(parents=True, exist_ok=True)
        RECEIPT.write_text(
            json.dumps(
                {
                    "finished_at": now.isoformat(),
                    "round_date": today.isoformat(),
                    "posted": posted,
                    "failed": failed,
                    "status": status,
                    "quiet_rounds": quiet,
                    "recent_finishes": history,
                    "airflow_run_id": airflow_run_id,
                    # 깨운 DAG가 이 둘로 알림과 자동 수정 이벤트를 만든다.
                    "problems": [redact(one)[:300] for one in problems[:5]],
                    "error": _as_event(error),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    except OSError as error:
        print(f"[marketing] 쪽지를 남기지 못했다: {type(error).__name__}")


def _report(
    settings: Any,
    *,
    today: date,
    posted: list[tuple[str, str, str, str]],
    broke: list[str],
    report: list[str],
    troubles: Sequence[str] = (),
    events: Sequence[str] = (),
    n8n_execution_id: str = "",
    airflow_run_id: str = "",
) -> bool:
    """자동화 내역을 보고한다. 보냈으면 참.

    ## 아무 일도 없었으면 조용하다

    키가 없어 올라간 곳이 없고 실패도 없는 회차는 **보내지 않는다.** 그 회차의 내용은 "오늘도
    아무것도 안 했다"뿐이고, 그것을 매일 보내면 받는 사람이 이 채널을 읽지 않게 된다. 켜졌는지
    궁금할 때 보는 자리는 따로 있다(`scripts/report_marketing_ready.py`).

    ## 올라간 글은 **주소와 내용까지** 싣는다

    주소만 보내면 받는 사람이 눌러서 확인해야 하고, 내용만 보내면 그 글이 실제로 올라갔는지
    확인할 길이 없다. 요약에는 둘 다 넣고, 올린 글 전문은 첨부로 보낸다 — 플랫폼 넷에 올린 날은
    전문이 메시지 상한을 넘는다.
    """
    if not posted and not broke and not troubles:
        print("[marketing] 올라간 글도 실패도 없다 — 보고하지 않는다")
        return False

    lines = [f"올림 {len(posted)}건" + (f" · 실패 {len(broke)}건" if broke else "")]
    # 맨 앞에 둔다. 보고가 길어 여러 조각으로 나뉘어도 첫 조각이 이미 남은 사건을 가리킨다.
    lines.extend(events)
    for name, title, url, text in posted:
        first = next((row for row in text.splitlines() if row.strip()), "")
        lines.append(f"- `{name}` {title}")
        lines.append(f"  {url}")
        lines.append(f"  > {first[:160]}")
    lines.extend(broke)
    lines.extend(f"- {trouble}" for trouble in troubles)

    attachment = notifications.Attachment(
        name=f"marketing-{today.isoformat()}.md",
        text=NEWLINE.join(
            [
                *report,
                "",
                "## 올린 글 전문",
                *[
                    f"### {name} — {title}{NEWLINE}{url}{NEWLINE}{NEWLINE}{text}"
                    for name, title, url, text in posted
                ],
            ]
        ),
    )
    # 추적 식별자를 **깨운 쪽과 같은 함수로** 만든다. 알림에서 Airflow 작업 로그로 돌아가는
    # 유일한 손잡이이고, 여기서 따로 만들면 두 쪽의 글자가 달라져 같은 회차를 못 찾는다.
    trace_id = trace.trace_for_run("publish_marketing", airflow_run_id) if airflow_run_id else ""
    return notifications.automation_report(
        notifications.WebhookTarget.of(
            settings,
            url=marketing.automation_webhook(
                automation=settings.automation_webhook_url,
                failure=settings.failure_webhook_url,
            ),
        ),
        logging.getLogger("marketing"),
        title=f"마케팅 발행 · {today.isoformat()}",
        lines=lines,
        trace_id=trace_id,
        links=[
            links.n8n_execution(settings.n8n_base_url, execution_id=n8n_execution_id),
            links.airflow_run(
                settings.airflow_base_url, dag_id="publish_marketing", run_id=airflow_run_id
            ),
            links.repo_file(
                settings.repo_base_url,
                path="scripts/marketing/run_round.py",
            ),
        ],
        attachments=[attachment],
        severity=_severity(broke, troubles),
    )


def _failure_events(
    settings: Any,
    broke: Sequence[str],
    error: Exception | None,
    *,
    airflow_run_id: str,
) -> list[str]:
    """이 회차의 실패를 오류 추적에 **한 번** 남기고, 보고와 쪽지에 함께 적을 줄을 돌려준다.

    같은 실패를 두 곳이 알린다 — 이 회차의 보고와, 쪽지를 읽은 깨운 쪽(`publish_marketing`)이다. 주소를
    쪽지에 실어 두면 깨운 쪽은 새 사건을 만들지 않고 같은 사건을 가리킨다.
    """
    if not broke:
        return []
    return error_events.record(
        error_events.ErrorEvents.of(settings),
        "마케팅 발행이 실패했다",
        list(broke),
        files=[("traceback.txt", "".join(traceback.format_exception(error)))] if error else [],
        trace_id=trace.trace_for_run("publish_marketing", airflow_run_id) if airflow_run_id else "",
    )


def _severity(broke: Sequence[str], troubles: Sequence[str]) -> notifications.Severity:
    if broke:
        return notifications.Severity.FAILURE
    return notifications.Severity.WARNING if troubles else notifications.Severity.SUCCESS


#: 중복 발행을 **원장이** 막는 인덱스의 이름.
#: 그림이 없으면 올라가지 않는 플랫폼. 이름으로 가르는 이유: 구현마다 "나는 그림이 필요한가"를
#: 묻게 하면 그 답을 쥔 쪽이 둘이 된다(선언과 구현). 지금 그런 플랫폼은 하나뿐이고, 둘째가
#: 생기는 날 이 상수가 집합이 된다.


POSTS_INDEX_NAME: Final = "uniq_platform_item"

#: 쪽지에 남기는 지난 회차 시각의 개수.
#:
#: 감시가 지난 하루를 세려면 하루에 도는 회차 수보다 넉넉히 많아야 한다. 끝없이 늘리지 않는
#: 이유: 쪽지는 한 장짜리 상태 파일이고, 이력은 원장과 기계 로그가 소유한다.
RECENT_FINISHES_KEPT: Final = 8


def _ensure_no_double_posting(database: Any) -> str:
    """같은 공고가 같은 플랫폼에 두 번 들어가지 못하게 원장에 못을 박는다.

    코드에 이미 두 겹의 확인이 있다(고를 때, 그리고 올리기 직전). 그런데 둘 다 **읽고 나서
    쓰는** 사이에 틈이 있다 — n8n이 같은 회차를 다시 돌리면 두 실행이 그 틈에서 겹칠 수 있다.
    인덱스는 그 틈을 원장 쪽에서 닫는다.

    발행 이력을 영구 보관하기로 했으므로(운영자 결정, 2026-12-10) 이 못은 영구히 유효하다 —
    달이 바뀌어도, 해가 바뀌어도 같은 공고는 다시 올라가지 않는다.

    `src/infra/db.py`의 `ensure_indexes()`에 넣지 않는 이유: 그 함수는 수집 cron과 재색인이
    예외를 감싸지 않고 부른다. 거기에 마케팅용 인덱스를 넣으면 그 생성이 실패하는 날 **수집이
    함께 죽는다** — 수집이 받아들일 이유가 없는 결합이다(그 파일이 같은 이유로 인증 인덱스를
    거부한다).

    ## 못이 안 박히면

    이미 중복이 들어 있으면 인덱스가 만들어지지 않는다. 그때 **지우지 않는다** — 무엇을
    남길지는 사람이 고를 일이고, 올라간 글을 기록에서 지우면 그 글은 어디에도 없게 된다.
    대신 그 사실을 돌려주어 회차 보고에 실린다. 코드의 두 겹은 그대로 일한다.
    """
    try:
        database[POSTS_COLLECTION].create_index(
            [("platform", 1), ("item_id", 1)],
            unique=True,
            name=POSTS_INDEX_NAME,
        )
    except Exception as trouble:  # noqa: BLE001 — 드라이버가 올리는 종류가 여럿이다
        return f"중복 방지 인덱스를 걸지 못했다({type(trouble).__name__}) — 원장에 이미 중복이 있을 수 있다"
    return ""


def _tell_stories(
    names: Sequence[str],
    *,
    platforms: dict[str, Any],
    publishers: dict[str, Any],
    settings: Any,
    database: Any,
    brand: str,
    dry_run: bool,
    report: list[str],
    noted: list[PlatformEntry],
    posted: list[tuple[str, str, str, str]],
    broke: list[str],
    troubles: list[str],
) -> None:
    """때가 된 플랫폼에 서비스 이야기 하나씩을 올리고, 공고 모음과 같은 보고에 싣는다."""
    if not names:
        return
    try:
        declared = _declaration("stories.toml")
        round_ = StoryRound(
            database=database,
            stories=stories_from(declared, platforms=names),
            rules=rules_from(declared["rules"]),
            cards=story_cards_from(
                declared, _declaration("cards.toml"), screens=MARKETING / "screens"
            ),
            brand=brand,
            site_url=settings.marketing_site_url,
        )
    except Exception as error:  # noqa: BLE001 - 공고 모음은 이미 올라갔다. 회차를 깨지 않는다
        troubles.append(f"이야기 선언을 읽지 못했다 — {_why(error)}: {error}")
        return
    for name in names:
        publisher = publishers[name]
        live = publisher.has_credentials() and not dry_run
        try:
            outcome = round_.run(name, platforms[name], publisher if live else None)
        except Exception as error:  # noqa: BLE001 - 이야기 하나가 회차와 다른 플랫폼을 막지 않는다
            troubles.append(f"`{name}` 이야기를 올리지 못했다 — {_why(error)}")
            continue
        if outcome.result is None:
            report.append(f"- `{name}` 이야기: {outcome.title} {outcome.note}".rstrip())
            if outcome.trouble:
                troubles.append(f"`{name}` {outcome.title} {outcome.note}")
            if not live and outcome.text:
                print(f"--- {name} 이야기 ---\n{outcome.text}\n")
            continue
        noted.append(
            entry_for(
                name,
                result=outcome.result,
                dry_run=False,
                has_credentials=True,
                title=outcome.title,
                body=outcome.text,
                item_id=outcome.title,
            )
        )
        if outcome.result.posted:
            report.append(f"- `{name}` 올림 · {outcome.title}\n  {outcome.result.url}")
            posted.append((name, outcome.title, outcome.result.url, outcome.text))
            if note := outcome.note or outcome.result.reason:
                troubles.append(f"`{name}` {outcome.title} {note}")
        else:
            report.append(f"- `{name}` **실패** — {outcome.result.reason} · {outcome.title}")
            broke.append(f"- `{name}` 실패 — {outcome.result.reason} · {outcome.title}")


@dataclass
class _Notes:
    """회차가 남기는 것. 중간에 멈춰도 여기까지의 일은 보고된다."""

    report: list[str]
    #: 올라간 글(플랫폼, 제목, 주소, 올린 글). 실패와 **따로 센다.** 둘이 다 비면 이 회차는 아무 일도
    #: 하지 않았고, 그런 회차까지 보고하면 받는 사람은 며칠 안에 이 알림을 읽지 않게 된다.
    posted: list[tuple[str, str, str, str]] = field(default_factory=list)
    broke: list[str] = field(default_factory=list)
    #: 글을 만들지 못한 플랫폼.
    unmade: list[str] = field(default_factory=list)
    #: 글은 나갔지만 모델이 실패해 품질이 떨어진 자리.
    troubles: list[str] = field(default_factory=list)
    #: 일지에 남길 것. **보고와 따로 모은다** — 보고는 사람이 읽는 글이고 이것은 표의 칸이다.
    #: 같은 것을 글에서 되뽑으려 하면 글을 바꿀 때마다 표가 조용히 깨진다.
    noted: list[PlatformEntry] = field(default_factory=list)
    #: 만든 글의 수.
    made: int = 0

    def skip(self, name: str, reason: str, *, title: str = "", body: str = "") -> None:
        self.report.append(f"- `{name}` 건너뜀: {reason}")
        self.noted.append(
            PlatformEntry(platform=name, state=SKIPPED, title=title, body=body, reason=reason)
        )

    def could_not_make(self, name: str, reason: str) -> None:
        self.skip(name, reason)
        self.unmade.append(self.report[-1])

    def already_today(self, name: str) -> None:
        self.report.append(f"- `{name}` 오늘 이미 올렸다 — 하루 한 편")

    @property
    def nothing_made(self) -> bool:
        """만들려던 글이 전부 실패했는가. 공고를 이미 모두 올려 만들 것이 없던 회차는 아니다."""
        return self.made == 0 and bool(self.unmade)


@dataclass(frozen=True)
class _Written:
    """플랫폼 하나에 올릴 글."""

    text: str
    replies: list[str]
    picks: list[Pick]

    @property
    def title(self) -> str:
        return self.text.splitlines()[0]


@dataclass(frozen=True)
class _DigestRound:
    """한 회차가 플랫폼마다 되풀이하는 일. 플랫폼 하나가 막혀도 나머지는 돈다."""

    platforms: dict[str, Any]
    digest: dict[str, Any]
    tails: dict[str, Any]
    labels: dict[str, Label]
    rules: Rules
    cards: Any
    settings: Any
    publishers: dict[str, Any]
    database: Any
    items: list[Item]
    today: date
    dry_run: bool
    notes: _Notes

    def run(self, name: str) -> None:
        """플랫폼 하나. 올리거나, 올리지 않은 이유를 남긴다."""
        ready = self._ready(name)
        live = ready and not self.dry_run
        written = self._write(name, live=live)
        if written is None:
            return
        self.notes.made += 1
        if not live:
            self._leave_unposted(name, written, ready=ready)
            return
        # **돈이 나가기 전에 상한을 본다.**
        if reason := self._over_the_cap(name):
            self.notes.skip(name, reason, title=written.title, body=written.text)
            return
        # 올리기 **직전**에 한 번 더 본다. 재시도가 같은 회차를 겹쳐 돌리면 그 사이에 원장이
        # 바뀐다.
        if _posted_today(self.database, name, today=self.today):
            self.notes.already_today(name)
            return
        images = self._pictures(name, written)
        if images is not None:
            self._publish(name, written, images)

    def _ready(self, name: str) -> bool:
        publisher = self.publishers.get(name)
        return publisher is not None and publisher.has_credentials()

    def _write(self, name: str, *, live: bool) -> _Written | None:
        """이 플랫폼의 글. 오늘 이미 올렸거나 만들지 못하면 `None`이고 이유는 남긴다."""
        declared = self.platforms[name]
        template = (MARKETING / "templates" / f"{name}.md").read_text(encoding="utf-8")
        try:
            # 하루 한 편. 낮 회차가 올렸으면 저녁 회차는 쉰다(실패했으면 다시 해 본다).
            if live and _posted_today(self.database, name, today=self.today):
                self.notes.already_today(name)
                return None
            # 이미 올린 공고는 **후보에서 뺀다.** 올리기 직전에만 막으면 그 회차는 한 편도
            # 올리지 못하고 끝난다 — 막는 것이 목적이 아니라 다음 공고를 올리는 것이 목적이다.
            seen = _already_posted(self.database, name)
        except Exception as error:  # noqa: BLE001
            # 세지 못하면 올리지 않는다. 같은 글을 두 번 올리는 쪽이 비싸다.
            self.notes.could_not_make(
                name,
                f"올린 기록을 읽지 못했다({type(error).__name__}) — "
                "중복을 막을 수 없어 올리지 않았다",
            )
            return None
        picks = pick(
            [one for one in self.items if one.item_id not in seen],
            self.today,
            replace(self.rules, order=tuple(declared.get("prefers", ())) or self.rules.order),
        )
        if not picks:
            self.notes.skip(name, f"모음을 채울 공고가 {self.rules.min_size}건이 안 된다")
            return None
        try:
            text, picks = self._compose(name, template, picks)
        except TemplateError as error:
            self.notes.could_not_make(name, f"글을 만들지 못했다 — {error}")
            return None
        return _Written(text, self._link_replies(declared, picks), picks)

    def _compose(self, name: str, template: str, picks: list[Pick]) -> tuple[str, list[Pick]]:
        declared, brand = self.platforms[name], self.digest["brand"]
        site_url = self.settings.marketing_site_url
        if declared.get("links_open") and site_url:
            site_url = tracked_link(site_url, source=name, campaign="digest")
        return compose(
            template,
            picks,
            today=self.today,
            labels=self.labels,
            style=str(declared.get("style", "full")),
            brand=str(brand["name"]),
            audience=str(brand["audience"]),
            tagline=str(brand["tagline"]),
            site_url=site_url,
            hashtags=hashtags_for(
                picks,
                self.tails["hashtags"],
                str(self.tails["default"]),
                base=str(self.tails.get("base", "")),
                limit=int(declared["max_hashtags"]),
            ),
            max_chars=int(declared["max_chars"]),
            # 글자 상한이 빠듯한 플랫폼(X)은 선언이 더 적은 건수를 허락한다.
            min_size=int(declared.get("min_size", self.rules.min_size)),
            measure=LENGTH_RULES[declared.get("length_rule", "characters")],
        )

    @staticmethod
    def _link_replies(declared: dict[str, Any], picks: list[Pick]) -> list[str]:
        if not declared.get("link_replies"):
            return []
        return link_posts(
            picks,
            max_chars=int(declared["max_chars"]),
            heading="🔗 원문 링크",
            max_links=int(declared.get("links_per_reply", len(picks))),
        )

    def _leave_unposted(self, name: str, written: _Written, *, ready: bool) -> None:
        """올리지 않은 날에도 **만든 글을 그대로** 일지에 남긴다.

        사람이 브레이크를 풀기 전에 눈으로 확인하는 것이 바로 이 글이다.
        """
        blocked_by = self.platforms[name].get("blocked_by") or "자격증명이 없거나 모양이 틀렸다"
        why = (
            "시험 실행(브레이크가 걸려 있다)"
            if self.dry_run
            else f"쓸 수 있는 키가 아직 없다({blocked_by})"
        )
        self.notes.report.append(f"- `{name}` 올리지 않음({why}) · {written.title}")
        self._note(
            name, written, None, ready=ready, body="\n\n".join([written.text, *written.replies])
        )
        print(f"--- {name} ---\n{written.text}\n")
        for reply in written.replies:
            print(f"--- {name} 댓글 ---\n{reply}\n")

    def _over_the_cap(self, name: str) -> str:
        """이번 달에 더 올릴 수 없는 이유. 올려도 되면 빈 글자다."""
        cap = cap_of(self.platforms[name])
        if cap <= 0:
            return ""
        try:
            count = _posted_this_month(self.database, name, today=self.today)
        except Exception as error:  # noqa: BLE001
            return (
                f"이번 달 게시 수를 세지 못했다({type(error).__name__}) — "
                "상한을 지킬 수 없어 올리지 않았다"
            )
        return cap_reason(name, posted=count, cap=cap) or ""

    def _pictures(self, name: str, written: _Written) -> tuple[str, ...] | None:
        """카드뉴스 주소. 그림이 꼭 필요한 플랫폼인데 만들지 못했으면 `None`이고 올리지 않는다."""
        declared = self.platforms[name]
        if not declared.get("cards"):
            return ()
        deck = self.cards.deck_for(
            _deck_request(
                written.picks,
                today=self.today,
                labels=self.labels,
                digest=self.digest,
                site_url=self.settings.marketing_site_url,
            )
        )
        if not deck.made and declared.get("needs_picture"):
            self.notes.skip(
                name,
                f"그림을 만들지 못했다 — {deck.reason}",
                title=written.title,
                body=written.text,
            )
            return None
        if not deck.made:
            self.notes.troubles.append(
                f"`{name}` 카드뉴스를 만들지 못해 글만 올렸다 — {deck.reason}"
            )
        return deck.urls

    def _publish(self, name: str, written: _Written, images: tuple[str, ...]) -> None:
        notes, title = self.notes, written.title
        result = self.publishers[name].publish(written.text, images=images, replies=written.replies)
        self._note(name, written, result, ready=True, body=written.text)
        if result.posted:
            _record_post(self.database, result, written.picks, today=self.today)
            notes.report.append(
                f"- `{name}` 올림 · {title} ({len(written.picks)}건)\n  {result.url}"
            )
            notes.posted.append((name, title, result.url, written.text))
            if result.reason:
                notes.troubles.append(f"`{name}` {result.reason}")
        elif result.skipped:
            notes.report.append(f"- `{name}` {result.reason}")
        else:
            notes.report.append(f"- `{name}` **실패** — {result.reason}")
            notes.broke.append(f"- `{name}` 실패 — {result.reason} · {title}")

    def _note(
        self, name: str, written: _Written, result: PublishResult | None, *, ready: bool, body: str
    ) -> None:
        self.notes.noted.append(
            entry_for(
                name,
                result=result,
                dry_run=self.dry_run,
                has_credentials=ready,
                title=written.title,
                body=body,
                item_id=",".join(entry.item.item_id for entry in written.picks),
            )
        )


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="그날의 공고로 플랫폼별 글을 만들어 올린다")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="올리지 않고 만들기만 한다. 설정값(`MARKETING_DRY_RUN`)이 참이면 이 깃발 없이도 그렇다",
    )
    parser.add_argument("--platform", default="", help="한 플랫폼만 돌린다")
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=0,
        help="새 공고로 볼 창(일). 수집이 밀린 날 넓힌다. 0이면 선언(`digest.toml`)의 값",
    )
    parser.add_argument("--n8n-execution-id", default="", help="이 회차를 돌린 n8n 실행 식별자")
    parser.add_argument("--airflow-run-id", default="", help="n8n을 깨운 Airflow 회차 식별자")
    return parser.parse_args(argv)


def _adopt_trace(airflow_run_id: str) -> None:
    """이 회차의 로그에 Airflow가 쓴 것과 같은 추적 식별자를 붙인다.

    알림의 식별자는 깨우는 쪽이 만드는데, 발행은 n8n이 돌리므로 그 환경에는 아무것도 오지 않는다. 같은
    함수로 다시 만들면 같은 글자가 되고(시험이 그 같음을 본다), 알림의 글자로 이 기계의 로그를 거를 수
    있다(`journalctl -t taco-marketing`).
    """
    if not airflow_run_id:
        return
    os.environ["TRACE_ID"] = trace.trace_for_run("publish_marketing", airflow_run_id)
    get_settings.cache_clear()
    configure_logging(get_settings())


def _why_empty(database: Any, rules: Rules) -> str:
    """**왜 비었는지 말한다.** "없다"만 말하면 수집이 멈춘 것인지 창이 좁은 것인지 알 수 없다."""
    newest = database["common_activities"].find_one({}, sort=[("last_seen_at", -1)])
    seen = newest.get("last_seen_at") if newest else None
    where = f"원장의 마지막 수집은 {seen}" if seen else "원장이 비어 있다"
    return (
        f"{marketing.NOTHING_TO_POST} — 마감 {rules.min_days}~{rules.max_days}일 또는 "
        f"최근 {rules.new_within_days}일 수집, {where}"
    )


def _write_journal(
    notes: _Notes, settings: Any, declared: dict[str, Any], *, today: date, n8n_execution_id: str
) -> None:
    """일지는 보고보다 **먼저** 남긴다.

    보고가 실패해도 기록은 남아야 하고, 기록의 성패를 보고에 한 줄로 실어야 한다. 순서를 뒤집으면
    "노션에 남았나"를 알 길이 없다.
    """
    journal = journal_from(
        token=settings.notion_token,
        database_id=str(declared["database"]["id"]),
        properties={k: str(v) for k, v in declared["properties"].items()},
        columns={k: str(v) for k, v in declared["columns"].items()},
    )
    trace_url = links.n8n_execution(settings.n8n_base_url, execution_id=n8n_execution_id).url
    written = journal.record(round_entry(today, tuple(notes.noted), trace_url=trace_url))
    if written.recorded:
        notes.report.append(f"- 일지에 남겼다 — {written.url}")
    elif notes.noted:
        # 남길 것이 있었는데 남기지 못한 때만 말한다. 아무 일도 없던 회차까지 말하면
        # 매 회차 같은 줄이 붙어 보고에서 읽히지 않게 된다.
        notes.report.append(f"- **일지에 남기지 못했다** — {written.reason}")


def _run_platforms(work: _DigestRound, names: Sequence[str]) -> Exception | None:
    """모음 글과 이야기를 올린다. 중간에 멈추면 그 예외를 **올리지 않고 돌려준다.**

    이미 올라간 글은 되돌릴 수 없다. 여기서 예외를 올리면 보고도 쪽지도 건너뛰고, 종료 코드가 0이
    아니므로 n8n이 회차를 다시 돌려 방금 올라간 글이 한 번 더 올라간다. 무엇이 나든 보고와 쪽지가
    먼저이고, 멈춘 사실은 부르는 쪽이 그 뒤에 올린다.
    """
    notes = work.notes
    try:
        for name in names:
            work.run(name)
        _tell_stories(
            [name for name in names if work.platforms[name].get("stories")],
            platforms=work.platforms,
            publishers=work.publishers,
            settings=work.settings,
            database=work.database,
            brand=str(work.digest["brand"]["name"]),
            dry_run=work.dry_run,
            report=notes.report,
            noted=notes.noted,
            posted=notes.posted,
            broke=notes.broke,
            troubles=notes.troubles,
        )
    except Exception as error:  # noqa: BLE001 - 무엇이 나든 보고와 쪽지가 먼저다
        stopped = f"회차가 중간에 멈췄다 — {type(error).__name__}: {error}"
        notes.report.append(f"- **{stopped}**")
        notes.broke.append(f"- {stopped}")
        return error
    return None


def _wrap_up(
    notes: _Notes,
    broken_by: Exception | None,
    settings: Any,
    args: argparse.Namespace,
    journal: dict[str, Any],
    *,
    today: date,
) -> None:
    """일지, 알림, 쪽지 순으로 남긴다."""
    notes.report.extend(f"- {trouble}" for trouble in notes.troubles)
    _write_journal(notes, settings, journal, today=today, n8n_execution_id=args.n8n_execution_id)
    events = _failure_events(settings, notes.broke, broken_by, airflow_run_id=args.airflow_run_id)
    _report(
        settings,
        today=today,
        posted=notes.posted,
        broke=notes.broke,
        troubles=notes.troubles,
        events=events,
        report=notes.report,
        n8n_execution_id=args.n8n_execution_id,
        airflow_run_id=args.airflow_run_id,
    )
    status = marketing.RAN_WITHOUT_TROUBLE
    if broken_by is not None:
        status = "깨짐"
    elif notes.nothing_made:
        status = "글을 한 편도 만들지 못했다"
    _leave_receipt(
        posted=len(notes.posted),
        failed=len(notes.broke),
        today=today,
        status=status,
        airflow_run_id=args.airflow_run_id,
        problems=[*events, *notes.broke] or (notes.unmade if notes.nothing_made else ()),
        error=broken_by,
    )
    print("\n".join(notes.report))


def _give_up(reason: str, message: str, *, today: date, airflow_run_id: str) -> None:
    """글을 만들기 전에 끝나는 회차. 이유를 화면과 쪽지에 남긴다."""
    print(f"[marketing] {message}")
    _leave_receipt(
        posted=0, failed=0, today=today, status=reason[:200], airflow_run_id=airflow_run_id
    )


def main(argv: list[str] | None = None) -> int:
    force_utf8_output()
    load_env_file()
    # 로그 모양을 **인자를 보기 전에** 세운다. 인자가 틀려 바로 끝나는 길에서도 그 사유가
    # 거를 수 있는 줄로 남아야 한다.
    configure_logging(get_settings())
    args = _arguments(argv)
    _adopt_trace(args.airflow_run_id)
    platforms = _declaration("platforms.toml")["platforms"]
    digest = _declaration("digest.toml")
    rules = Rules.from_declared(digest["rules"], digest.get("filters"))
    if args.lookback_days > 0:
        rules = replace(rules, new_within_days=max(rules.new_within_days, args.lookback_days))
    # 선언은 **원장을 읽기 전에 모두** 읽는다. 게시한 뒤에 읽다가 깨지면 보고도 쪽지도 남지 않고,
    # n8n이 회차를 다시 돌린다.
    labels = labels_from(digest["labels"])
    tails = _declaration("hashtags.toml")
    journal = _declaration("journal.toml")
    # 카드뉴스는 선언에 `cards = true`인 플랫폼만 쓴다. 선언을 읽지 못해도 회차는 돌아야 하므로,
    # 읽지 못한 사실을 든 채로 도는 구현이 돌아온다 — 조용히 성공하지 않는다.
    cards = cards_from(_declaration("cards.toml"))
    settings = get_settings()
    publishers = _publishers(settings)
    names = [args.platform] if args.platform else list(platforms)
    today = datetime.now(UTC).date()

    # **선언이 틀린 것을 먼저 거절한다.** 원장을 읽은 뒤에 보면, 원장이 빈 날에는 선언 오류가
    # "쓸 공고가 없다"(종료 코드 1)로 덮여 손댈 곳이 엉뚱하게 가리켜진다.
    if broken := _undeclared(names, platforms) or _unpaired(platforms, publishers):
        _give_up(
            f"선언이 틀렸다 — {broken}", broken, today=today, airflow_run_id=args.airflow_run_id
        )
        return 2

    database = get_batch_db()
    # 올리기 전에 못을 박는다 — 뒤에 박으면 이 회차가 이미 중복을 넣은 뒤다.
    if nail := _ensure_no_double_posting(database):
        print(f"[marketing] {nail}")
    items = _items(database, today=today, rules=rules)
    if not items:
        empty = _why_empty(database, rules)
        _give_up(empty, empty, today=today, airflow_run_id=args.airflow_run_id)
        return 1

    notes = _Notes([f"**마케팅 회차** · {today.isoformat()}"])
    work = _DigestRound(
        platforms=platforms,
        digest=digest,
        tails=tails,
        labels=labels,
        rules=rules,
        cards=cards,
        settings=settings,
        publishers=publishers,
        database=database,
        items=items,
        today=today,
        # 브레이크는 **둘 중 하나라도 참이면** 걸린다 — 깃발로 한 번 돌려 보는 것과, 설정값으로
        # 늘 꺼 두는 것은 서로를 덮지 않아야 한다.
        dry_run=args.dry_run or settings.marketing_dry_run,
        notes=notes,
    )
    broken_by = _run_platforms(work, names)
    _wrap_up(notes, broken_by, settings, args, journal, today=today)
    if broken_by is not None:
        # 보고와 쪽지를 남긴 **뒤에** 올린다. 올리지 않으면 멈춘 회차가 초록으로 끝난다.
        raise broken_by
    if notes.nothing_made:
        print("[marketing] 글을 한 편도 만들지 못했다")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
