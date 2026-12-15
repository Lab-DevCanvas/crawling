"""회차의 결과를 **일지 한 줄로 번역한다.** 바깥을 부르지 않는 순수 변환이다.

여기가 하는 일은 둘뿐이다 — 플랫폼 하나의 처지를 정하는 것(`entry_for`)과, 그 처지들을 모아
줄 전체의 처지를 정하는 것(`round_state`). 부르는 법과 칸에 넣는 모양은 `src/infra/`가 안다.

## 왜 처지를 회차가 아니라 여기서 정하나

회차는 이미 할 일이 많다(고르기·쓰기·올리기·상한·중복). 거기에 "이것을 일지에 뭐라고 적을까"가
섞이면, 글자를 바꾸고 싶을 때 회차 코드를 읽어야 한다. 그리고 그 판단에는 **시험할 가치가
있다** — 다섯 가지 처지가 뒤섞이면 "조용히 멈춘 날"이 "아무 일 없던 날"로 보인다.
"""

from __future__ import annotations

from datetime import date
from typing import Final

from src.core.ports.marketing_journal import (
    DRY_RUN,
    NO_CREDENTIALS,
    POSTED,
    SKIPPED,
    TRIED_AND_FAILED,
    PlatformEntry,
    RoundEntry,
)
from src.core.ports.marketing_publisher import PublishResult

#: 올린 것도 실패한 것도 없을 때 줄에 적는 말.
PARTIAL: Final = "일부 실패"


def entry_for(
    platform: str,
    *,
    result: PublishResult | None,
    dry_run: bool,
    has_credentials: bool,
    title: str = "",
    body: str = "",
    item_id: str = "",
    skip_reason: str = "",
) -> PlatformEntry:
    """플랫폼 하나가 그날 어떻게 되었는지 정한다.

    **순서가 뜻을 가진다.** 브레이크가 걸린 날에는 올리려는 시도 자체가 없으므로, 접속 값이
    없는 것보다 시험 실행이 먼저 읽혀야 한다 — 그러지 않으면 브레이크를 푸는 날 "값이 없다"가
    갑자기 "실패"로 바뀌어, 바뀐 것이 브레이크인지 값인지 알 수 없다.
    """
    common = {"platform": platform, "title": title, "body": body, "item_id": item_id}
    if skip_reason:
        return PlatformEntry(state=SKIPPED, reason=skip_reason, **common)
    if dry_run:
        return PlatformEntry(state=DRY_RUN, reason="브레이크가 걸려 있다(만들기만 했다)", **common)
    if not has_credentials:
        return PlatformEntry(state=NO_CREDENTIALS, reason="접속 값이 아직 없다", **common)
    if result is None:
        return PlatformEntry(state=SKIPPED, reason="이 회차가 이 플랫폼을 돌지 않았다", **common)
    if result.posted:
        return PlatformEntry(state=POSTED, url=result.url, **common)
    if result.skipped:
        return PlatformEntry(state=SKIPPED, reason=result.reason, **common)
    return PlatformEntry(state=TRIED_AND_FAILED, reason=result.reason, **common)


def round_state(platforms: tuple[PlatformEntry, ...]) -> str:
    """줄 전체의 처지. **올라간 것이 하나라도 있으면 그날은 돈 것이다.**

    올림과 실패가 섞인 날을 따로 두는 이유: 그 날을 `올림`이라 적으면 실패가 가려지고,
    `실패`라 적으면 올라간 글이 가려진다. 사람이 표를 훑을 때 색으로 찾는 것이 그 섞인 날이다.
    """
    states = {entry.state for entry in platforms}
    posted = POSTED in states
    failed = TRIED_AND_FAILED in states
    if posted and failed:
        return PARTIAL
    if posted:
        return POSTED
    if failed:
        return TRIED_AND_FAILED
    if DRY_RUN in states:
        return DRY_RUN
    return SKIPPED


def round_entry(
    day: date, platforms: tuple[PlatformEntry, ...], *, trace_url: str = ""
) -> RoundEntry:
    """하루치 줄을 만든다."""
    return RoundEntry(day=day, platforms=platforms, trace_url=trace_url)
