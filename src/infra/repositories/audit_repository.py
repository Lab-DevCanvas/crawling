"""`audit_events` 접근 구현 — 기간이 지나면 **저장소가 스스로 지운다.**

## 왜 보존 기간을 두는가

이 기록은 **자동으로 쌓인다**(요청마다, 회차마다). 지우지 않으면 쓰이지 않는 옛 기록이 디스크를
먹고, 그 기계는 수집과 검색이 함께 쓰는 기계다 — 디스크가 차면 멀쩡한 기능이 함께 죽는다.

기간을 저장소에 맡기는 이유: 지우는 작업을 따로 두면 그 작업이 멈춘 것을 아무도 모른다. 아무것도
실패하지 않고 디스크만 줄어드는 부류의 고장이다.

기간은 선언(`deploy/observability.toml`)이 소유하고, 그 값과 이 파일의 값이 같은지는 시험이
대조한다 — 문서와 코드가 다른 말을 하면 문서 쪽이 믿기고, 그러면 사람이 없는 기록을 찾는다.

## 왜 남기지 못한 것을 예외로 올리지 않는가

이유는 계약(`src/core/ports/audit_repository.py`)에 적혀 있다. 여기서는 그 약속을 지킨다 —
어떤 저장소 오류도 부르는 쪽으로 새지 않게 한다.
"""

from __future__ import annotations

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from pymongo import DESCENDING
from pymongo.database import Database
from pymongo.errors import PyMongoError

from src.core.types.audit_event import AuditEvent, AuditKind, AuditOutcome

_COLLECTION = "audit_events"
_KST = ZoneInfo("Asia/Seoul")

#: 기록을 보관하는 기간(일). 선언과 같아야 한다 — 시험이 대조한다.
RETENTION_DAYS = 30

logger = logging.getLogger("taco_infocroll.api.audit")


class AuditRepository:
    """감사 기록을 담고 꺼낸다."""

    def __init__(self, db: Database) -> None:
        self._collection = db[_COLLECTION]
        self._ready = False

    def _ensure(self) -> None:
        """조회를 받칠 인덱스와 **기간 만료**. 처음 쓸 때 한 번만 만든다."""
        if self._ready:
            return
        self._collection.create_index([("at", DESCENDING)], name="recent_events")
        self._collection.create_index("trace_id", name="by_trace")
        # 기간이 지난 문서를 저장소가 지운다. 초 단위로 넘긴다 — 일 단위 인자가 없다.
        self._collection.create_index(
            "at", expireAfterSeconds=RETENTION_DAYS * 24 * 60 * 60, name="expire_events"
        )
        self._ready = True

    def record(self, event: AuditEvent) -> None:
        try:
            self._ensure()
            self._collection.insert_one(event.as_document())
        except PyMongoError as error:
            # **삼키되 말한다.** 조용히 넘기면 원장이 죽은 동안 기록이 비는데, 그 빈 자리는
            # "일이 없었다"로 읽힌다.
            logger.warning("감사 기록을 남기지 못했다: %s (%s)", event.action, error)

    def since(self, moment: datetime, *, limit: int = 200) -> tuple[AuditEvent, ...]:
        self._ensure()
        rows = (
            self._collection.find({"at": {"$gte": moment}})
            .sort("at", DESCENDING)
            .limit(max(1, limit))
        )
        return tuple(_to_event(row) for row in rows)

    def tally(self, moment: datetime) -> dict[str, int]:
        self._ensure()
        grouped = self._collection.aggregate(
            [
                {"$match": {"at": {"$gte": moment}}},
                {
                    "$group": {
                        "_id": {"kind": "$kind", "outcome": "$outcome"},
                        "count": {"$sum": 1},
                    }
                },
            ]
        )
        return {
            f"{row['_id'].get('kind', '?')}:{row['_id'].get('outcome', '?')}": int(row["count"])
            for row in grouped
        }


def _to_event(row: dict[str, object]) -> AuditEvent:
    """저장된 문서를 값으로 바꾼다 — **모르는 값을 추측하지 않는다.**

    옛 문서에 칸이 없거나 뒤에 더해진 종류가 들어 있을 수 있다. 그때 터지면 조회가 통째로 비므로,
    읽을 수 없는 종류는 그 사실이 보이는 기본값으로 읽는다.
    """
    at = row.get("at")
    duration = row.get("duration_ms")
    detail = row.get("detail")
    return AuditEvent(
        at=at if isinstance(at, datetime) else datetime.now(_KST),
        trace_id=str(row.get("trace_id", "")),
        kind=_as_kind(row.get("kind")),
        action=str(row.get("action", "")),
        outcome=_as_outcome(row.get("outcome")),
        actor=str(row.get("actor", "")),
        machine=str(row.get("machine", "")),
        duration_ms=duration if isinstance(duration, int) else None,
        detail=detail if isinstance(detail, dict) else {},
    )


def _as_kind(value: object) -> AuditKind:
    try:
        return AuditKind(str(value))
    except ValueError:
        # 읽을 수 없는 종류를 **흔히 쓰이는 종류로 읽지 않는다** — 그러면 읽지 못했다는 사실이
        # 그 종류에 섞여 사라지고, 하루 요약이 그 기록을 요청으로 센다. 쓰는 자리가 없는 값으로
        # 읽으면 요약에 그 줄이 나타나는 것 자체가 "알아보지 못한 기록이 있다"는 신호가 된다.
        return AuditKind.UNKNOWN


def _as_outcome(value: object) -> AuditOutcome:
    try:
        return AuditOutcome(str(value))
    except ValueError:
        # 읽을 수 없는 결과를 성공으로 읽지 않는다 — 그러면 실패가 조용히 사라진다.
        return AuditOutcome.FAILED
