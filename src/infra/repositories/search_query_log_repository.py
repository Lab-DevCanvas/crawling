"""
SearchQueryLogRepository — `search_queries` 컬렉션의 유일한 데이터 접근 지점.

역할/범위: 실제로 들어온 검색 질문을 남기고, 평가가 그것을 읽어 **사람이 쓴 질문 집합과
대조**한다. 왜 남기는지는 `src/core/ports/search_query_log.py`가 소유한다.

보관: `asked_at`의 TTL 인덱스로 `collection_record_retention_days`를 그대로 쓴다. 기간을 따로
두지 않는 이유: 이 기록의 쓸모는 "요즘 사람들이 무엇을 묻는가"이고, 오래된 질문은 그 질문에
답해야 하는 공고가 이미 마감된 뒤라 대조의 기준이 되지 못한다. 수집 기록과 같은 기간을 쓰면
사람이 외워야 할 숫자가 늘지 않는다.

**남기는 것은 질문 본문과 결과 개수와 상태뿐이다.** 프로필·필터·이력에는 사용자가 자기에 대해
적은 것이 들어 있고 이 기록의 쓸모는 "무엇을 물었나"에만 있다 — 쓸모 없는 개인 정보를 들고
있으면 지켜야 할 것만 늘어난다. 누가 물었는지도 남기지 않는다.
"""

from datetime import UTC, datetime

from pymongo.database import Database

from src.shared.config import get_settings

#: 질문 본문을 이 길이에서 자른다. 질문이 아니라 본문 전체를 붙여 넣은 요청이 들어오면 기록이
#: 커지고, 대조에 쓰는 것은 앞부분이다.
MAX_MESSAGE_LENGTH = 500


class SearchQueryLogRepository:
    def __init__(self, db: Database):
        self._collection = db["search_queries"]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        days = get_settings().collection_record_retention_days
        self._collection.create_index(
            "asked_at", expireAfterSeconds=days * 86400, name="ttl_asked_at"
        )
        # 대조는 "기간 안의 질문을 최근 순으로 훑는 것"이라 이 하나로 끝난다.
        self._collection.create_index([("asked_at", -1)], name="idx_asked_at")

    def record(
        self,
        *,
        message: str,
        result_count: int,
        status: str,
        asked_at: datetime | None = None,
    ) -> None:
        """질문 하나를 남긴다. 빈 질문은 남기지 않는다 — 대조에 쓸 것이 없다.

        `asked_at`을 받을 수 있게 둔 이유: 시각을 여기서만 읽으면 같은 입력에 같은 출력을 내지
        않아, 순서를 고정하는 시험이 시계에 걸린다. 운영에서는 넘기지 않는다.
        """
        trimmed = message.strip()[:MAX_MESSAGE_LENGTH]
        if not trimmed:
            return
        self._collection.insert_one(
            {
                "message": trimmed,
                "result_count": result_count,
                "status": status,
                "asked_at": asked_at or datetime.now(UTC),
            }
        )

    def recent(self, *, limit: int) -> list[dict]:
        """최근 질문. 사람이 쓴 질문 집합과 대조할 때 읽는다."""
        return list(self._collection.find({}, {"_id": 0}).sort("asked_at", -1).limit(limit))
