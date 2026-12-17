"""
저장된 공고의 기간 상태를 **읽는 날 기준으로** 다시 판정한다.

저장된 `period_status`는 마지막으로 수집한 날의 판정이다. 마감된 공고는 사이트 목록에서 사라져 다시
수집되지 않으므로, 그 값을 그대로 내보내면 끝난 공고가 계속 "진행 중"으로 보인다.

저장값을 날마다 고쳐 쓰지 않는 이유: 문서 내용이 바뀌면 검색 색인이 그 공고를 다시 처리한다. 마감일은
이미 저장돼 있으므로 읽을 때 비교하면 쓰기 없이 언제나 맞는 값이 나온다.
"""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

EXPIRED = "expired"

_KST = ZoneInfo("Asia/Seoul")


def today_kst() -> date:
    return datetime.now(_KST).date()


def has_ended(period_end: object, today: date) -> bool:
    """마감일이 지났는가. 마감 당일은 아직 진행 중이고, 마감일이 없으면 끝났다고 보지 않는다."""
    return bool(period_end) and str(period_end)[:10] < today.isoformat()


def current_period_status(period_status: str | None, period_end: object, today: date) -> str | None:
    return EXPIRED if has_ended(period_end, today) else period_status
