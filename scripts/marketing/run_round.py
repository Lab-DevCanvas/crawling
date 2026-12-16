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
import sys
import tomllib
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from scripts.console import force_utf8_output  # noqa: E402
from scripts.env_file import load_env_file  # noqa: E402  (아래에서 다시 적지 않는다)
from scripts.orchestration import (  # noqa: E402
    links,
    marketing,
    notifications,
    repair_events,
    trace,
)
from scripts.orchestration.diagnostics import NEWLINE, redact  # noqa: E402
from src.core.ports.marketing_card import CardRequest  # noqa: E402
from src.core.ports.marketing_journal import SKIPPED, PlatformEntry  # noqa: E402
from src.core.ports.marketing_publisher import PublishResult  # noqa: E402
from src.core.services.marketing.composing import (  # noqa: E402
    LENGTH_RULES,
    TemplateError,
    clean_text,
    deadline_text,
    one_line,
    render,
)
from src.core.services.marketing.journal import entry_for, round_entry  # noqa: E402
from src.core.services.marketing.limits import (  # noqa: E402
    POSTS_COLLECTION,
    cap_of,
    cap_reason,
    month_key,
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
from src.infra.marketing.cards import cards_from  # noqa: E402
from src.infra.marketing.notion_journal import journal_from  # noqa: E402
from src.infra.marketing.publishers import (  # noqa: E402
    InstagramPublisher,
    LinkedInPublisher,
    ThreadsPublisher,
    XPublisher,
)
from src.shared.config.settings import get_settings  # noqa: E402
from src.shared.observability.logging_setup import configure_logging  # noqa: E402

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
    # 정렬을 적는 이유: 상한만 두고 정렬을 비우면 창에 600건이 넘는 날 **후보가 회차마다
    # 달라진다.** 그러면 같은 날 두 회차가 서로 다른 글을 고르고, 재시도가 원래와 다른 글을
    # 올린다 — 무엇이 올라갈지 아무도 미리 말할 수 없는 상태가 된다.
    rows = database["common_activities"].find(
        {"last_seen_at": {"$gte": since}}, limit=600, sort=[("last_seen_at", -1)]
    )
    for raw in rows:
        end = str(raw.get("period_end") or "")
        deadline: date | None = None
        if len(end) == 10:
            try:
                deadline = date.fromisoformat(end)
            except ValueError:
                deadline = None
        # 마감일 없이 마감된 공고(신청이 끝난 상시 사업 등)는 상태로만 알 수 있다.
        if raw.get("period_status") == "expired" or (deadline is not None and deadline < today):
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
                always_open=raw.get("period_status") == "always_open",
            )
        )
    return [one for one in found if one.title and one.link]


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

    읽지 못하면 **그대로 올린다**(0으로 깎지 않는다). 0으로 읽으면 "아직 안 올렸다"가 되어
    상한을 넘겨 올리게 되고, 그 글은 되돌릴 수 없다. 모르는 채로 올리는 쪽이 비싸다.

    그 실패를 받아 "올리지 않는다"로 바꾸는 일은 **부르는 쪽**이 한다 — 플랫폼 하나를 세지
    못한 것이 나머지 플랫폼까지 멈출 이유는 아니어서, 회차를 깨뜨리지 않고 그 플랫폼만
    건너뛴다.
    """
    return int(
        database[POSTS_COLLECTION].count_documents(
            {"platform": platform, "month": month_key(today)}
        )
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


def _record_post(database: Any, result: PublishResult, item: Item, *, today: date) -> None:
    """올라간 글을 원장에 남긴다. 남기지 못해도 **회차를 깨뜨리지 않는다.**

    깨뜨리지 않는 이유: 글은 이미 바깥에 올라갔다. 그 뒤에 예외로 죽으면 나머지 플랫폼이 돌지
    못하고 알림도 가지 않아, 올라간 사실이 어디에도 남지 않는다. 대신 소리내어 적는다 —
    기록이 빠지면 그만큼 상한을 늦게 세기 때문이다.
    """
    try:
        database[POSTS_COLLECTION].insert_one(
            {
                "platform": result.platform,
                "month": month_key(today),
                "posted_at": datetime.now(UTC),
                "item_id": item.item_id,
                "title": item.title,
                "url": result.url,
            }
        )
    except Exception as error:  # noqa: BLE001
        print(f"[marketing] 올린 글을 기록하지 못했다({type(error).__name__}) — 상한 계수가 늦는다")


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


def _tail_for(category: str, declared: dict[str, Any]) -> str:
    """그 분야의 꼬리말. 분야를 모르면 선언이 정한 기본값.

    문구가 **코드 밖에 있는** 이유는 이 폴더의 다른 선언과 같다(`marketing/hashtags.toml`) —
    꼬리말은 사람이 자주 바꾸는 말이고, 코드 안에 두면 그 한 줄을 고치는 일이 배포가 된다.
    분야가 빠진 채로 도는 것은 `scripts/check_registration.py`가 막는다.
    """
    return str(declared["hashtags"].get(category) or declared["default"])


def _summary_line(item: Item, *, model: Any, platform: str, troubles: list[str]) -> str:
    """한 줄 요약. 모델이 없거나 실패하면 **원문 요약의 앞부분**을 쓴다.

    비워 두지 않는 이유: 비면 빈 줄이 남은 글이 그대로 게시된다. 원문을 통째로 쓰지 않는 이유:
    원장의 요약이 공고 전문인 경우가 있어, 수천 자가 한 줄 요약 자리에 들어간다.

    실패는 `troubles`에 적는다. 적지 않으면 모델이 계속 실패해도 글은 나가므로, 제공자가 모델을
    내린 날부터 문구 품질이 떨어진 사실을 아무도 알 수 없다.
    """
    fallback = one_line(item.summary)
    if model is None:
        return fallback
    try:
        asked = (
            f"아래 공고를 {platform}에 올릴 **한 문장**으로 줄인다. 과장하지 않고, "
            f"없는 사실을 더하지 않는다. 문장 하나만 답한다.\n\n"
            f"제목: {item.title}\n요약: {item.summary}"
        )
        written = one_line(str(model(asked)))
    except Exception as error:  # noqa: BLE001 — 글을 못 만드는 것보다 원문을 쓰는 것이 낫다
        troubles.append(f"`{platform}` 요약 모델 호출 실패({_why(error)}) — 원문 앞부분을 썼다")
        return fallback
    if not written:
        troubles.append(
            f"`{platform}` 요약 모델이 쓸 수 있는 답을 주지 않았다 — 원문 앞부분을 썼다"
        )
    return written or fallback


def _why(error: Exception) -> str:
    """예외의 종류와 응답 번호. 본문을 싣지 않는 이유: 요청 내용이 섞여 들어올 수 있다."""
    code = getattr(error, "code", None)
    return f"{type(error).__name__} {code}" if isinstance(code, int) else type(error).__name__


def _pick_for(
    platform: str,
    declared: dict[str, Any],
    slots: dict[str, Any],
    items: list[Item],
    *,
    today: date,
    model: Any,
    troubles: list[str],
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

    # 중복을 가르는 일은 **선정 모듈이 한다** — 같은 사실을 두 곳에서 지키면 한쪽을 고칠 때
    # 다른 쪽이 조용히 남는다.
    closing = pick_closing(
        fitting,
        today,
        min_days=slots[CLOSING]["min_days"],
        max_days=slots[CLOSING]["max_days"],
        used=used,
    )
    if closing is not None:
        picks.append((slots[CLOSING]["title"], closing))
        used.append(closing)

    if model is not None:
        # 후보를 `fitting`에서 고른다. `items` 전체를 주면 플랫폼 거르기가 **모델 자리에서만**
        # 통째로 무력해진다 — 그 거르기는 그 플랫폼에 어울리지 않는 글이 나가지 않게 하려고
        # 있는 것인데, 앞 두 자리에만 걸려 있었다.
        pool = candidates_for_choice(fitting, used, prefers=declared.get("prefers", ()))[:25]
        if pool:
            asked = pick_prompt(
                pool, criteria=slots[CHOSEN]["criteria"], platform=platform, today=today
            )
            try:
                picked = item_by_id(pool, str(model(asked)))
            except Exception as error:  # noqa: BLE001 — 모델이 죽어도 앞 두 자리는 살아 있다
                picked = None
                troubles.append(f"`{platform}` 소재 선택 모델 호출 실패({_why(error)})")
            if picked is not None:
                picks.append((slots[CHOSEN]["title"], picked))
    return picks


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
        notifications.WebhookTarget(
            url=marketing.automation_webhook(
                automation=settings.automation_webhook_url,
                failure=settings.failure_webhook_url,
            )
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


def _severity(broke: Sequence[str], troubles: Sequence[str]) -> notifications.Severity:
    if broke:
        return notifications.Severity.FAILURE
    return notifications.Severity.WARNING if troubles else notifications.Severity.SUCCESS


#: 중복 발행을 **원장이** 막는 인덱스의 이름.
#: 그림이 없으면 올라가지 않는 플랫폼. 이름으로 가르는 이유: 구현마다 "나는 그림이 필요한가"를
#: 묻게 하면 그 답을 쥔 쪽이 둘이 된다(선언과 구현). 지금 그런 플랫폼은 하나뿐이고, 둘째가
#: 생기는 날 이 상수가 집합이 된다.
NEEDS_PICTURE: Final = "instagram"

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


def main(argv: list[str] | None = None) -> int:
    force_utf8_output()
    load_env_file()
    # 로그 모양을 **인자를 보기 전에** 세운다. 인자가 틀려 바로 끝나는 길에서도 그 사유가
    # 거를 수 있는 줄로 남아야 한다 — 그 줄이 없으면 회차가 왜 아무것도 하지 않았는지
    # 기계의 로그에서 찾을 수 없다.
    configure_logging(get_settings())
    parser = argparse.ArgumentParser(description="그날의 공고로 플랫폼별 글을 만들어 올린다")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="올리지 않고 만들기만 한다. 설정값(`MARKETING_DRY_RUN`)이 참이면 이 깃발 없이도 그렇다",
    )
    parser.add_argument("--platform", default="", help="한 플랫폼만 돌린다")
    parser.add_argument("--lookback-days", type=int, default=3, help="원장에서 볼 창(일)")
    parser.add_argument("--n8n-execution-id", default="", help="이 회차를 돌린 n8n 실행 식별자")
    parser.add_argument("--airflow-run-id", default="", help="n8n을 깨운 Airflow 회차 식별자")
    args = parser.parse_args(argv)
    # 식별자가 정해지는 것은 회차 이름을 받은 **뒤**다. 그래서 모양을 세우는 일과 식별자를
    # 붙이는 일을 가른다.
    #
    # 왜 여기서 만드는가: 알림의 식별자는 깨우는 쪽이 만들어 넘기는 구조인데, 발행은 n8n이
    # 돌리므로 그 환경에는 아무것도 오지 않았다. 같은 함수로 **다시** 만들면 같은 글자가
    # 되고(시험이 그 같음을 본다), 그제서야 알림의 글자로 이 기계의 로그를 거를 수 있다
    # (`journalctl -t taco-marketing`).
    if args.airflow_run_id:
        os.environ["TRACE_ID"] = trace.trace_for_run("publish_marketing", args.airflow_run_id)
        get_settings.cache_clear()
        configure_logging(get_settings())
    platforms = _declaration("platforms.toml")["platforms"]
    slots = _declaration("selection.toml")["slots"]
    tails = _declaration("hashtags.toml")
    journal_declared = _declaration("journal.toml")
    # 카드 그림은 **한 플랫폼만** 쓴다. 선언을 읽지 못해도 회차는 돌아야 하므로, 읽지 못한
    # 사실을 든 채로 도는 구현이 돌아온다 — 조용히 성공하지 않는다.
    cards = cards_from(_declaration("cards.toml"))
    settings = get_settings()
    # 브레이크는 **둘 중 하나라도 참이면** 걸린다 — 깃발로 한 번 돌려 보는 것과, 설정값으로
    # 늘 꺼 두는 것은 서로를 덮지 않아야 한다.
    dry_run = args.dry_run or settings.marketing_dry_run

    # **선언이 틀린 것을 먼저 거절한다.** 원장을 읽은 뒤에 보면, 원장이 빈 날에는 선언 오류가
    # "쓸 공고가 없다"(종료 코드 1)로 덮여 손댈 곳이 엉뚱하게 가리켜진다.
    chosen_names = [args.platform] if args.platform else list(platforms)
    publishers = _publishers(settings)
    for broken in (_undeclared(chosen_names, platforms), _unpaired(platforms, publishers)):
        if broken:
            print(f"[marketing] {broken}")
            _leave_receipt(
                posted=0,
                failed=0,
                today=datetime.now(UTC).date(),
                status=f"선언이 틀렸다 — {broken}"[:200],
                airflow_run_id=args.airflow_run_id,
            )
            return 2

    today = datetime.now(UTC).date()
    database = get_batch_db()
    # 올리기 전에 못을 박는다 — 뒤에 박으면 이 회차가 이미 중복을 넣은 뒤다.
    if nail := _ensure_no_double_posting(database):
        print(f"[marketing] {nail}")
    items = _items(database, today=today, lookback_days=args.lookback_days)
    if not items:
        # **왜 비었는지 말한다.** "없다"만 말하면 수집이 멈춘 것인지 창이 좁은 것인지 알 수
        # 없어, 손댈 곳을 찾느라 사람이 원장을 직접 뒤져야 한다.
        newest = database["common_activities"].find_one({}, sort=[("last_seen_at", -1)])
        seen = newest.get("last_seen_at") if newest else None
        where = f"원장의 마지막 수집은 {seen}" if seen else "원장이 비어 있다"
        empty = f"{marketing.NOTHING_TO_POST} — 창 {args.lookback_days}일, {where}"
        print(f"[marketing] {empty}")
        _leave_receipt(
            posted=0,
            failed=0,
            today=today,
            status=empty[:200],
            airflow_run_id=args.airflow_run_id,
        )
        return 1

    model = None
    if settings.marketing_google_ai_api_key:
        from src.infra.marketing.model import gemini_caller  # noqa: PLC0415

        model = gemini_caller(settings.marketing_google_ai_api_key)

    report: list[str] = [f"**마케팅 회차** · {today.isoformat()}"]
    results: list[PublishResult] = []
    made = 0
    # 올라간 글과 진짜 실패를 **따로 센다.** 둘이 다 비면 이 회차는 아무 일도 하지 않았고,
    # 그런 회차까지 보고하면 받는 사람은 며칠 안에 이 알림을 읽지 않게 된다 — 그러면 정작
    # 올라간 글도 묻힌다.
    posted: list[tuple[str, str, str, str]] = []  # (플랫폼, 제목, 주소, 올린 글)
    broke: list[str] = []
    #: 글을 만들지 못한 플랫폼.
    unmade: list[str] = []
    #: 글은 나갔지만 모델이 실패해 품질이 떨어진 자리.
    troubles: list[str] = []

    # 회차 몸통을 감싸는 이유: **이미 올라간 글은 되돌릴 수 없다.**
    #
    # 중간에 예외가 나면 보고도 쪽지도 건너뛰는데, 그 상태에서 종료 코드가 0이 아니므로
    # n8n이 회차를 **다시 돌린다**(재시도의 주인이 n8n이다). 그러면 방금 올라간 글이 한 번
    # 더 올라간다. 그래서 무엇이 나든 보고와 쪽지는 먼저 남기고, 멈춘 사실은 그 뒤에 올린다.
    # 일지에 남길 것. **보고와 따로 모은다** — 보고는 사람이 읽는 글이고 이것은 표의 칸이다.
    # 같은 것을 글에서 되뽑으려 하면 글을 바꿀 때마다 표가 조용히 깨진다.
    noted: list[PlatformEntry] = []
    broken_by: Exception | None = None
    try:
        for name in chosen_names:
            declared = platforms[name]
            template = (MARKETING / "templates" / f"{name}.md").read_text(encoding="utf-8")
            # 이미 올린 소재는 **후보에서 뺀다.** 올리기 직전에만 막으면 그 회차는 글을 한 편도
            # 올리지 않고 끝난다 — 막는 것이 목적이 아니라 **다음 공고를 올리는 것**이 목적이다.
            try:
                seen = _already_posted(database, name)
            except Exception as error:  # noqa: BLE001
                # 세지 못하면 올리지 않는다. 같은 글을 두 번 올리는 쪽이 비싸다.
                report.append(
                    f"- `{name}` 건너뜀: 이미 올린 소재를 읽지 못했다"
                    f"({type(error).__name__}) — 중복을 막을 수 없어 올리지 않았다"
                )
                unmade.append(report[-1])
                noted.append(
                    PlatformEntry(
                        platform=name,
                        state=SKIPPED,
                        reason=f"이미 올린 소재를 읽지 못했다({type(error).__name__})",
                    )
                )
                continue
            fresh = [one for one in items if one.item_id not in seen]

            # **돈을 쓰기 전에** 브레이크와 자격증명을 본다. 글을 만드는 일이 모델 호출이므로,
            # 뒤에서 거르면 올리지도 않을 글에 매 회차 값을 치른다(플랫폼마다 두 번).
            publisher = publishers.get(name)
            ready = publisher is not None and publisher.has_credentials()
            writer = None if (dry_run or not ready) else model

            picks = _pick_for(
                name, declared, slots, fresh, today=today, model=writer, troubles=troubles
            )

            # 선언이 정한 건수만큼만 올린다. 자리가 셋이어도 하루 한 건이 기본이다.
            for slot_title, item in picks[: int(declared.get("posts_per_round", 1))]:
                values = {
                    "slot_title": slot_title,
                    "title": item.title,
                    "summary_line": _summary_line(
                        item, model=writer, platform=name, troubles=troubles
                    ),
                    "deadline": deadline_text(item.deadline, always_open=item.always_open),
                    "link": item.link,
                    "hashtags": _tail_for(item.category, tails),
                }
                try:
                    text = render(
                        template,
                        values,
                        max_chars=int(declared["max_chars"]),
                        measure=LENGTH_RULES[declared.get("length_rule", "characters")],
                    )
                except TemplateError as error:
                    report.append(f"- `{name}` 글을 만들지 못했다 — {error}")
                    unmade.append(report[-1])
                    noted.append(
                        PlatformEntry(
                            platform=name,
                            state=SKIPPED,
                            title=item.title,
                            item_id=item.item_id,
                            reason=f"글을 만들지 못했다 — {error}",
                        )
                    )
                    continue
                made += 1
                if dry_run or not ready:
                    why = (
                        "시험 실행(브레이크가 걸려 있다)"
                        if dry_run
                        else f"키가 아직 없다({declared.get('blocked_by') or '자격증명 미등록'})"
                    )
                    report.append(f"- `{name}` 올리지 않음({why}) · {item.title}")
                    # 올리지 않은 날에도 **만든 글을 그대로** 일지에 남긴다. 사람이 브레이크를
                    # 풀기 전에 눈으로 확인하는 것이 바로 이 글이다.
                    noted.append(
                        entry_for(
                            name,
                            result=None,
                            dry_run=dry_run,
                            has_credentials=ready,
                            title=item.title,
                            body=text,
                            item_id=item.item_id,
                        )
                    )
                    print(f"--- {name} ---\n{text}\n")
                    continue
                # **돈이 나가기 전에 상한을 본다.** 선언에 적힌 상한을 읽는 쪽이 없어, 시험 실행을
                # 끄는 순간 상한 없이 도는 상태였다.
                cap = cap_of(declared)
                if cap > 0:
                    try:
                        posted_count = _posted_this_month(database, name, today=today)
                    except Exception as error:  # noqa: BLE001
                        # 세지 못하면 **올리지 않는다.** 모르는 채로 올리는 쪽이 비싸다.
                        report.append(
                            f"- `{name}` 건너뜀: 이번 달 게시 수를 세지 못했다"
                            f"({type(error).__name__}) — 상한을 지킬 수 없어 올리지 않았다"
                        )
                        noted.append(
                            PlatformEntry(
                                platform=name,
                                state=SKIPPED,
                                title=item.title,
                                body=text,
                                item_id=item.item_id,
                                reason=f"이번 달 게시 수를 세지 못했다({type(error).__name__})",
                            )
                        )
                        continue
                    blocked = cap_reason(name, posted=posted_count, cap=cap)
                    if blocked:
                        report.append(f"- `{name}` {blocked}")
                        noted.append(
                            PlatformEntry(
                                platform=name,
                                state=SKIPPED,
                                title=item.title,
                                body=text,
                                item_id=item.item_id,
                                reason=blocked,
                            )
                        )
                        continue

                # 올리기 **직전**에 한 번 더 본다. 위의 걸러내기는 회차가 시작될 때의 모습이고,
                # 재시도가 같은 회차를 겹쳐 돌리면 그 사이에 원장이 바뀐다.
                if item.item_id in _already_posted(database, name):
                    report.append(f"- `{name}` 건너뜀: 이미 올린 소재다 · {item.title}")
                    noted.append(
                        PlatformEntry(
                            platform=name,
                            state=SKIPPED,
                            title=item.title,
                            item_id=item.item_id,
                            reason="이미 올린 소재다",
                        )
                    )
                    continue

                # **그림이 있어야 올라가는 플랫폼**은 올리기 전에 카드를 만든다. 만들지 못하면
                # 그 플랫폼만 건너뛴다 — 그림은 하나만 쓰는 것이므로 나머지를 멈출 이유가 없다.
                picture = ""
                if name == NEEDS_PICTURE:
                    card = cards.card_for(
                        CardRequest(
                            slot_title=slot_title,
                            title=item.title,
                            deadline=values["deadline"],
                            category=item.category,
                            item_id=item.item_id,
                            day=today.isoformat(),
                        )
                    )
                    if not card.made:
                        report.append(f"- `{name}` 건너뜀: 그림을 만들지 못했다 — {card.reason}")
                        noted.append(
                            PlatformEntry(
                                platform=name,
                                state=SKIPPED,
                                title=item.title,
                                body=text,
                                item_id=item.item_id,
                                reason=f"그림을 만들지 못했다 — {card.reason}",
                            )
                        )
                        continue
                    picture = card.url
                    if not card.model_background:
                        # 떨어진 사실을 남긴다 — 조용히 떨어지면 "왜 요즘 배경이 다 똑같지"를
                        # 아무도 설명하지 못한다. 선언이 템플릿이면 이것이 정상이다.
                        report.append(f"- `{name}` 배경은 템플릿으로 그렸다")

                result = publishers[name].publish(text, image_url=picture)
                results.append(result)
                noted.append(
                    entry_for(
                        name,
                        result=result,
                        dry_run=False,
                        has_credentials=True,
                        title=item.title,
                        body=text,
                        item_id=item.item_id,
                    )
                )
                if result.posted:
                    _record_post(database, result, item, today=today)
                    report.append(f"- `{name}` 올림 · {item.title}\n  {result.url}")
                    posted.append((name, item.title, result.url, text))
                elif result.skipped:
                    report.append(f"- `{name}` {result.reason}")
                else:
                    report.append(f"- `{name}` **실패** — {result.reason}")
                    broke.append(f"- `{name}` 실패 — {result.reason} · {item.title}")

    except Exception as error:  # noqa: BLE001 - 무엇이 나든 보고와 쪽지가 먼저다
        broken_by = error
        stopped = f"회차가 중간에 멈췄다 — {type(error).__name__}: {error}"
        report.append(f"- **{stopped}**")
        broke.append(f"- {stopped}")

    report.extend(f"- {trouble}" for trouble in troubles)

    # 일지는 보고보다 **먼저** 남긴다. 보고가 실패해도 기록은 남아야 하고, 기록의 성패를
    # 보고에 한 줄로 실어야 하기 때문이다 — 순서를 뒤집으면 "노션에 남았나"를 알 길이 없다.
    journal = journal_from(
        token=settings.notion_token,
        database_id=str(journal_declared["database"]["id"]),
        properties={k: str(v) for k, v in journal_declared["properties"].items()},
        columns={k: str(v) for k, v in journal_declared["columns"].items()},
    )
    written = journal.record(
        round_entry(
            today,
            tuple(noted),
            trace_url=links.n8n_execution(
                settings.n8n_base_url, execution_id=args.n8n_execution_id
            ).url,
        )
    )
    if written.recorded:
        report.append(f"- 일지에 남겼다 — {written.url}")
    elif noted:
        # 남길 것이 있었는데 남기지 못한 때만 말한다. 아무 일도 없던 회차까지 말하면
        # 매 회차 같은 줄이 붙어 보고에서 읽히지 않게 된다.
        report.append(f"- **일지에 남기지 못했다** — {written.reason}")

    _report(
        settings,
        today=today,
        posted=posted,
        broke=broke,
        troubles=troubles,
        report=report,
        n8n_execution_id=args.n8n_execution_id,
        airflow_run_id=args.airflow_run_id,
    )
    nothing_made = made == 0 and bool(unmade)
    status = marketing.RAN_WITHOUT_TROUBLE
    if broken_by is not None:
        status = "깨짐"
    elif nothing_made:
        status = "글을 한 편도 만들지 못했다"
    _leave_receipt(
        posted=len(posted),
        failed=len(broke),
        today=today,
        status=status,
        airflow_run_id=args.airflow_run_id,
        problems=broke or (unmade if nothing_made else ()),
        error=broken_by,
    )
    print("\n".join(report))
    if broken_by is not None:
        # 보고와 쪽지를 남긴 **뒤에** 올린다. 올리지 않으면 멈춘 회차가 초록으로 끝난다.
        raise broken_by
    if nothing_made:
        # 만들려던 글이 전부 실패한 것은 **고장이다**(종료 코드 1). 공고를 이미 모두 올려서 만들
        # 것이 없던 회차는 고장이 아니다.
        print("[marketing] 글을 한 편도 만들지 못했다")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
