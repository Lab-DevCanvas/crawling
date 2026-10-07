"""search_sync_events의 공고별 최신 작업 계약. _id는 detail_id, 별도 카운터 문서는 순번만 갖는다."""

from dataclasses import dataclass


@dataclass
class SearchSyncEvent:
    detail_id: str
    fingerprint: str
    revision: int
    kind: str = "event"
