"""`evaluation_variant_rounds` 접근 구현.

## 왜 TTL을 두지 않는가

이 기록은 **적고 오래 쓴다.** 회차는 사람이 눌러야 돌고(하루에 몇 번이다), 조합을 고르는 근거는
몇 주 전 회차와 견주는 일이다. 트레이스처럼 자동으로 쌓이는 기록과 다르다 — 그쪽은 보존 기간이
필요하지만 이쪽은 지워지면 비교의 근거가 사라진다.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from pymongo import DESCENDING
from pymongo.database import Database

from src.core.types.variant_round import VariantRound

_COLLECTION = "evaluation_variant_rounds"
_KST = ZoneInfo("Asia/Seoul")


class VariantRoundRepository:
    """회차를 담고 꺼낸다."""

    def __init__(self, db: Database) -> None:
        self._collection = db[_COLLECTION]
        self._ready = False

    def _ensure(self) -> None:
        """조회 순서를 받칠 인덱스. 처음 쓸 때 한 번만 만든다."""
        if self._ready:
            return
        self._collection.create_index([("created_at", DESCENDING)], name="recent_rounds")
        self._collection.create_index("round_id", unique=True, name="uniq_round")
        self._ready = True

    def save(self, round_: VariantRound) -> None:
        self._ensure()
        self._collection.replace_one(
            {"round_id": round_.id},
            {
                "round_id": round_.id,
                "created_at": round_.created_at,
                "dataset": round_.dataset,
                "variants": list(round_.variants),
                "questions": round_.questions,
                "scores": round_.scores,
                "problem": round_.problem,
                "comparisons": list(round_.comparisons),
            },
            upsert=True,
        )

    def recent(self, limit: int) -> tuple[VariantRound, ...]:
        self._ensure()
        rows = self._collection.find().sort("created_at", DESCENDING).limit(max(1, limit))
        return tuple(_to_round(row) for row in rows)


def _to_round(row: dict[str, object]) -> VariantRound:
    """저장된 문서를 값으로 바꾼다 — **없는 칸을 추측하지 않는다.**

    옛 문서에 칸이 비어 있을 수 있다(기록을 더하면서 모양이 늘어난다). 그때 터지면 화면 전체가
    비므로, 빈 칸은 "모른다"에 해당하는 기본값으로 읽고 그 사실이 화면에 그대로 보이게 둔다.
    """
    created = row.get("created_at")
    variants = row.get("variants")
    scores = row.get("scores")
    comparisons = row.get("comparisons")
    return VariantRound(
        id=str(row.get("round_id", "")),
        # 시간대를 잃은 값은 KST로 읽는다 — 저장할 때 KST로 넣기 때문이다.
        created_at=created if isinstance(created, datetime) else datetime.now(_KST),
        dataset=str(row.get("dataset", "")),
        variants=tuple(str(name) for name in variants) if isinstance(variants, list) else (),
        questions=int(str(row.get("questions", 0) or 0)),
        scores=scores if isinstance(scores, dict) else {},
        problem=str(row.get("problem", "")),
        comparisons=tuple(comparisons) if isinstance(comparisons, list) else (),
    )
