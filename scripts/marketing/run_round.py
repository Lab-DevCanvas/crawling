"""마케팅 회차 진입점 — **그날의 공고로 플랫폼별 글을 만들어 올린다.**

실행:
    python scripts/marketing/run_round.py --dry-run     # 올리지 않고 만들기만
    python scripts/marketing/run_round.py               # 준비된 플랫폼에 올린다
    python scripts/marketing/run_round.py --platform x  # 한 곳만

로직: 소재 선정은 `src/core/services/marketing/selection.py`, 글 만들기는 같은 폴더의
`composing.py`, 올리는 일은 `src/infra/marketing/publishers.py`. 이 파일은 **조립**만 한다.

## 왜 올리지 못해도 종료 코드가 0인가

네 곳 중 둘만 올라가는 것이 **정상적인 결과**다. 셋이 앱 심사를 기다리고 있어서 그렇다. 그것을
실패로 끝내면 회차가 매일 빨간불이 되고, 그 빨간불은 한 달 안에 아무도 보지 않게 된다.

0이 아닌 코드로 끝나는 것은 **회차가 제 일을 못했을 때**다 — 소재를 하나도 찾지 못했거나,
글을 한 편도 만들지 못했을 때. 그때는 손댈 곳이 있다.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import tomllib
import urllib.request
from datetime import UTC, date, datetime, timedelta
from typing import Any

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from scripts.console import force_utf8_output  # noqa: E402
from scripts.env_file import load_env_file  # noqa: E402
from src.core.ports.marketing_publisher import PublishResult  # noqa: E402
from src.core.services.marketing.composing import (  # noqa: E402
    TemplateError,
    clean_text,
    render,
)
from src.core.services.marketing.selection import (  # noqa: E402
    CHOSEN,
    CLOSING,
    FRESH,
    Item,
    candidates_for_choice,
    for_platform,
    item_by_id,
    pick_closing,
    pick_fresh,
    pick_prompt,
)
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.marketing.publishers import (  # noqa: E402
    InstagramPublisher,
    LinkedInPublisher,
    ThreadsPublisher,
    XPublisher,
)
from src.shared.config.settings import get_settings  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
MARKETING = ROOT / "marketing"


def _declaration(name: str) -> dict[str, Any]:
    return tomllib.loads((MARKETING / name).read_text(encoding="utf-8"))


def _items(database: Any, *, today: date, lookback_days: int) -> list[Item]:
    """원장에서 이번 회차가 볼 공고를 읽는다.

    창을 두는 이유: 전부 읽으면 1만 건이 넘고 그중 대부분은 오늘 쓸 일이 없다. 마감이 지난
    것도 뺀다 — 끝난 공고를 알려 주는 글은 읽는 사람에게 해롭다.
    """
    since = datetime.combine(today - timedelta(days=lookback_days), datetime.min.time(), tzinfo=UTC)
    found: list[Item] = []
    for raw in database["common_activities"].find({"last_seen_at": {"$gte": since}}, limit=600):
        end = str(raw.get("period_end") or "")
        deadline: date | None = None
        if len(end) == 10:
            try:
                deadline = date.fromisoformat(end)
            except ValueError:
                deadline = None
        if deadline is not None and deadline < today:
            continue
        first = raw.get("first_collected_at")
        is_new = bool(first and getattr(first, "date", lambda: None)() == today)
        found.append(
            Item(
                item_id=str(raw.get("opportunity_id") or raw.get("_id")),
                title=clean_text(str(raw.get("title") or "")),
                summary=clean_text(str(raw.get("summary") or "")),
                link=str(raw.get("detail_url") or "").strip(),
                category=str(raw.get("category") or "").strip(),
                deadline=deadline,
                is_new=is_new,
            )
        )
    return [one for one in found if one.title and one.link]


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


#: 분야에서 꼬리말을 만든다. 공고마다 다른 말을 지어내지 않는 이유: 지어내면 매번 달라져
#: 브랜드가 흐려지고, 그 한 줄 때문에 모델을 한 번 더 불러야 한다.
HASHTAGS: dict[str, str] = {
    "contest": "#공모전 #대학생",
    "activity": "#대외활동 #대학생",
    "job": "#채용 #취업",
    "youth-policy": "#청년정책 #지원사업",
    "housing": "#주거지원 #청년",
    "government-policy": "#정부지원 #정책",
}


def _summary_line(item: Item, *, model: Any, platform: str) -> str:
    """한 줄 요약. 모델이 없거나 실패하면 **원문 요약을 그대로 쓴다.**

    비워 두지 않는 이유: 비면 글에 구멍이 생기고 그 글이 그대로 올라간다. 원문 요약은 사람이
    쓴 것이라 그대로 써도 뜻이 통한다.
    """
    if model is None:
        return item.summary
    try:
        asked = (
            f"아래 공고를 {platform}에 올릴 **한 문장**으로 줄인다. 과장하지 않고, "
            f"없는 사실을 더하지 않는다. 문장 하나만 답한다.\n\n"
            f"제목: {item.title}\n요약: {item.summary}"
        )
        return str(model(asked)).strip() or item.summary
    except Exception:  # noqa: BLE001 — 글을 못 만드는 것보다 원문을 쓰는 것이 낫다
        return item.summary


def _notify(webhook: str, lines: list[str]) -> None:
    """마케팅 전용 채널로 알린다. 주소가 없으면 조용히 넘어간다(로컬·CI)."""
    if not webhook:
        return
    body = json.dumps({"content": "\n".join(lines)[:1900]}).encode("utf-8")
    request = urllib.request.Request(
        webhook, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        urllib.request.urlopen(request, timeout=10).close()  # noqa: S310
    except Exception as error:  # noqa: BLE001
        print(f"[marketing] alert failed: {type(error).__name__}")


def _pick_for(
    platform: str,
    declared: dict[str, Any],
    slots: dict[str, Any],
    items: list[Item],
    *,
    today: date,
    model: Any,
) -> list[tuple[str, Item]]:
    """그 플랫폼이 오늘 쓸 소재를 자리 순서대로 고른다."""
    used: list[Item] = []
    picks: list[tuple[str, Item]] = []
    # 기계가 고르는 두 자리도 **그 플랫폼 독자에 맞는 것 안에서** 고른다. 거치지 않으면
    # "마감이 가장 가까운 것"이 곧 "그 채널과 상관 없는 것"이 된다.
    fitting = for_platform(items, declared.get("prefers", ()))

    fresh = pick_fresh(fitting, today)
    if fresh is not None:
        picks.append((slots[FRESH]["title"], fresh))
        used.append(fresh)

    closing = pick_closing(
        fitting, today, min_days=slots[CLOSING]["min_days"], max_days=slots[CLOSING]["max_days"]
    )
    if closing is not None and closing.item_id not in {one.item_id for one in used}:
        picks.append((slots[CLOSING]["title"], closing))
        used.append(closing)

    if model is not None:
        pool = candidates_for_choice(items, used, prefers=declared.get("prefers", ()))[:25]
        if pool:
            asked = pick_prompt(
                pool, criteria=slots[CHOSEN]["criteria"], platform=platform, today=today
            )
            try:
                picked = item_by_id(pool, str(model(asked)))
            except Exception:  # noqa: BLE001 — 모델이 죽어도 앞 두 자리는 살아 있다
                picked = None
            if picked is not None:
                picks.append((slots[CHOSEN]["title"], picked))
    return picks


def main() -> int:
    parser = argparse.ArgumentParser(description="그날의 공고로 플랫폼별 글을 만들어 올린다")
    parser.add_argument("--dry-run", action="store_true", help="올리지 않고 만들기만 한다")
    parser.add_argument("--platform", default="", help="한 플랫폼만 돌린다")
    parser.add_argument("--lookback-days", type=int, default=3, help="원장에서 볼 창(일)")
    args = parser.parse_args()
    force_utf8_output()
    load_env_file()

    platforms = _declaration("platforms.toml")["platforms"]
    slots = _declaration("selection.toml")["slots"]
    settings = get_settings()

    today = datetime.now(UTC).date()
    database = get_batch_db()
    items = _items(database, today=today, lookback_days=args.lookback_days)
    if not items:
        # **왜 비었는지 말한다.** "없다"만 말하면 수집이 멈춘 것인지 창이 좁은 것인지 알 수
        # 없어, 손댈 곳을 찾느라 사람이 원장을 직접 뒤져야 한다.
        newest = database["common_activities"].find_one({}, sort=[("last_seen_at", -1)])
        seen = newest.get("last_seen_at") if newest else None
        where = f"원장의 마지막 수집은 {seen}" if seen else "원장이 비어 있다"
        print(f"[marketing] 쓸 공고가 없다 — 창 {args.lookback_days}일, {where}")
        return 1

    model = None
    if settings.marketing_google_ai_api_key:
        from src.infra.marketing.model import gemini_caller  # noqa: PLC0415

        model = gemini_caller(settings.marketing_google_ai_api_key)

    chosen_names = [args.platform] if args.platform else list(platforms)
    publishers = _publishers(settings)
    report: list[str] = [f"**마케팅 회차** · {today.isoformat()}"]
    results: list[PublishResult] = []
    made = 0

    for name in chosen_names:
        declared = platforms.get(name)
        if declared is None:
            print(f"[marketing] undeclared platform: {name}")
            return 2
        template = (MARKETING / "templates" / f"{name}.md").read_text(encoding="utf-8")
        picks = _pick_for(name, declared, slots, items, today=today, model=model)

        # 선언이 정한 건수만큼만 올린다. 자리가 셋이어도 하루 한 건이 기본이다.
        for slot_title, item in picks[: int(declared.get("posts_per_round", 1))]:
            values = {
                "slot_title": slot_title,
                "title": item.title,
                "summary_line": _summary_line(item, model=model, platform=name),
                "deadline": item.deadline.isoformat() if item.deadline else "상시 모집",
                "link": item.link,
                "hashtags": HASHTAGS.get(item.category, "#대학생 #지원사업"),
            }
            try:
                text = render(template, values, max_chars=int(declared["max_chars"]))
            except TemplateError as error:
                report.append(f"- `{name}` 글을 만들지 못했다 — {error}")
                continue
            made += 1
            if args.dry_run or not declared.get("publish_ready"):
                why = (
                    "시험 실행"
                    if args.dry_run
                    else declared.get("blocked_by") or "아직 켜지지 않았다"
                )
                report.append(f"- `{name}` 올리지 않음({why}) · {item.title}")
                print(f"--- {name} ---\n{text}\n")
                continue
            result = publishers[name].publish(text)
            results.append(result)
            if result.posted:
                report.append(f"- `{name}` 올림 · {item.title}\n  {result.url}")
            elif result.skipped:
                report.append(f"- `{name}` {result.reason}")
            else:
                report.append(f"- `{name}` **실패** — {result.reason}")

    _notify(settings.marketing_discord_webhook_url, report)
    print("\n".join(report))
    if made == 0:
        print("[marketing] produced no text at all")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
