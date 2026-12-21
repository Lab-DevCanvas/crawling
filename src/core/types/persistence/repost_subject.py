"""재게시 판정에 필요한 값만 담은 공고 하나.

문서 전체를 읽으면 본문까지 메모리에 올라 소스 하나에 수백 MB가 든다. 판정은 제목·마감일·기관·지역만
보므로 저장소에서 그 칸만 꺼내 이 모양으로 넘긴다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class RepostSubject:
    """`find_same_source_repost_candidates()`가 보는 값."""

    opportunity_id: str
    source: str
    title: str | None
    category: str | None
    period_end: str | None
    first_collected_at: datetime
    organization: str = ""
    regions: tuple[str, ...] = ()
    #: 이미 흡수됐으면 흡수한 문서의 식별자.
    merged_into: str | None = None
