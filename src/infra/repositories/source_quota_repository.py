"""
SourceQuotaRepository — `source_quota_markers` 컬렉션의 유일한 데이터 접근 지점.

역할/범위: "이 소스는 오늘 호출 한도를 다 썼다"는 표시를 남긴다. 수집기는 프로세스가 회차마다 새로
뜨므로 메모리에 남길 수 없고, 표시가 없으면 같은 날 다음 회차가 한도 초과 요청을 한 번 더 보낸다.

날짜는 한국 시간이다. 공공데이터포털의 일일 한도가 한국 시간 자정에 풀리기 때문이다. 표시는 며칠
뒤 TTL 인덱스로 지워진다 — 문서 `_id`에 날짜가 들어 있어 어제 표시는 이미 효력이 없고, 지우는 것은
쌓이지 않게 하려는 것뿐이다.
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from pymongo.database import Database

_KST = ZoneInfo("Asia/Seoul")
_MARKER_TTL_SECONDS = 3 * 86400


def _today_key(source: str) -> str:
    return f"{source}:{datetime.now(_KST).date().isoformat()}"


class SourceQuotaRepository:
    def __init__(self, db: Database):
        self._collection = db["source_quota_markers"]
        self._collection.create_index(
            "marked_at", expireAfterSeconds=_MARKER_TTL_SECONDS, name="ttl_marked_at"
        )

    def is_exhausted_today(self, source: str) -> bool:
        return self._collection.find_one({"_id": _today_key(source)}) is not None

    def mark_exhausted(self, source: str) -> None:
        self._collection.update_one(
            {"_id": _today_key(source)},
            {"$set": {"source": source, "marked_at": datetime.now(UTC)}},
            upsert=True,
        )
