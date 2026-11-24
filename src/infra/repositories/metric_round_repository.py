"""`evaluation_metric_rounds` 접근 구현.

## 왜 TTL을 두지 않는가

`variant_round_repository.py`와 같은 이유다 — 이 기록은 **적고 오래 쓴다.** 회차는 사람이
눌러야 돌고, 조합과 코드를 고르는 근거는 몇 주 전 회차와 견주는 일이다. 지워지면 비교의
근거가 사라진다.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from pymongo import DESCENDING
from pymongo.database import Database

from src.core.types.metric_round import MetricReading, MetricRound

_COLLECTION = "evaluation_metric_rounds"
_KST = ZoneInfo("Asia/Seoul")


class MetricRoundRepository:
    """지표 회차를 담고 꺼낸다."""

    def __init__(self, db: Database) -> None:
        self._collection = db[_COLLECTION]
        self._ready = False

    def _ensure(self) -> None:
        """조회 순서를 받칠 인덱스. 처음 쓸 때 한 번만 만든다."""
        if self._ready:
            return
        self._collection.create_index([("created_at", DESCENDING)], name="recent_metric_rounds")
        self._collection.create_index("round_id", unique=True, name="uniq_metric_round")
        # 파이프라인으로 거르는 조회가 기본 쓰임이다 — 색인이 없으면 회차가 쌓일수록 느려진다.
        self._collection.create_index(
            [("pipeline", 1), ("created_at", DESCENDING)], name="pipeline_rounds"
        )
        self._ready = True

    def save(self, round_: MetricRound) -> None:
        self._ensure()
        self._collection.update_one(
            {"round_id": round_.id},
            {
                "$set": {
                    "round_id": round_.id,
                    "created_at": round_.created_at,
                    "pipeline": round_.pipeline,
                    "variant": round_.variant,
                    "status": round_.status,
                    "failures": list(round_.failures),
                    "warnings": list(round_.warnings),
                    "commit": round_.commit,
                    "budget_enabled": round_.budget_enabled,
                    "golden_set": dict(round_.golden_set),
                    "readings": [
                        {
                            "name": reading.name,
                            "value": reading.value,
                            "sample_size": reading.sample_size,
                            "detail": reading.detail,
                            "gating": reading.gating,
                        }
                        for reading in round_.readings
                    ],
                }
            },
            upsert=True,
        )

    def recent(self, limit: int, *, pipeline: str = "") -> tuple[MetricRound, ...]:
        self._ensure()
        query = {"pipeline": pipeline} if pipeline else {}
        rows = (
            self._collection.find(query, {"_id": 0})
            .sort("created_at", DESCENDING)
            .limit(max(1, limit))
        )
        return tuple(_round(row) for row in rows)


def _round(row: dict) -> MetricRound:
    created = row.get("created_at")
    return MetricRound(
        id=row["round_id"],
        created_at=created if isinstance(created, datetime) else datetime.now(_KST),
        pipeline=row.get("pipeline", ""),
        variant=row.get("variant", ""),
        status=row.get("status", "pass"),
        readings=tuple(
            MetricReading(
                name=reading["name"],
                value=float(reading.get("value", 0.0)),
                sample_size=int(reading.get("sample_size", 0)),
                detail=reading.get("detail", {}),
                # 옛 문서에는 이 열이 없다. 기본을 **참**으로 두는 이유: 그때는 기계 라벨 지표가
                # 없었으므로 전부 판정에 쓰였고, 거짓으로 두면 옛 회차의 지표가 전부 "판정에
                # 쓰이지 않았다"로 보인다.
                gating=bool(reading.get("gating", True)),
            )
            for reading in row.get("readings", ())
        ),
        failures=tuple(row.get("failures", ())),
        warnings=tuple(row.get("warnings", ())),
        commit=row.get("commit", "unknown"),
        budget_enabled=bool(row.get("budget_enabled", False)),
        golden_set=row.get("golden_set", {}),
    )
