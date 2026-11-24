"""
`evaluation_item_labels` 접근 구현 — 기계가 만든 공고별 라벨의 유일한 데이터 접근 지점.

역할/범위: 담고 읽는다. 왜 사람의 판정과 다른 컬렉션인지는
`src/core/ports/evaluation_labels.py`가, 값의 범위는 `src/core/types/evaluation_label.py`가
소유한다.

## 왜 유일 인덱스를 거는가

**Mongo에는 스키마가 없다.** 같은 (질문, 항목)에 라벨이 둘 들어오면 표에 같은 행이 두 번
보이고, 지표가 그 카드를 두 번 세어 비율이 1을 넘을 수 있다 — 1을 넘는 비율은 읽는 사람이
지표가 깨진 것으로 본다. 그래서 짝에 유일 인덱스를 건다.

## 보관 기간을 두지 않는다

판정·질문과 같은 이유다. 라벨은 정답집의 일부이고, 지워지면 그 회차의 숫자를 되짚을 수 없다.
"""

from datetime import UTC, datetime
from typing import Any

from pymongo import ASCENDING
from pymongo.database import Database

from src.core.types.evaluation_label import ItemLabelRecord

ITEM_LABELS = "evaluation_item_labels"


class ItemLabelRepository:
    def __init__(self, db: Database):
        self._collection = db[ITEM_LABELS]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        self._collection.create_index(
            [("question_id", ASCENDING), ("item_id", ASCENDING)],
            unique=True,
            name="uniq_question_item_label",
        )

    def upsert(self, record: ItemLabelRecord) -> bool:
        """담는다. **사람이 손댄 라벨은 건너뛴다**(Port의 계약 참고).

        건너뛸지 판단하려고 먼저 읽는다 — 조건부 갱신 한 번으로도 되지만, 그러면 "건너뛰었다"와
        "담았다"를 돌려줄 수 없고 회차가 몇 건을 보존했는지 말하지 못한다.
        """
        existing = self._collection.find_one(
            {"question_id": record.question_id, "item_id": record.item_id}, {"_id": 0}
        )
        if existing is not None and _record(existing).is_human_owned():
            return False
        now = datetime.now(UTC)
        self._collection.update_one(
            {"question_id": record.question_id, "item_id": record.item_id},
            {
                "$set": {**_document(record), "updated_at": now},
                # 처음 담긴 시각은 덮지 않는다 — 덮으면 생성 회차를 다시 돌릴 때마다 모든
                # 라벨이 "방금 만들어진 것"이 되어 언제부터 있던 라벨인지 알 수 없다.
                "$setOnInsert": {"created_at": record.created_at or now},
            },
            upsert=True,
        )
        return True

    def list_for_question(self, question_id: str) -> tuple[ItemLabelRecord, ...]:
        rows = self._collection.find({"question_id": question_id}, {"_id": 0}).sort(
            "item_id", ASCENDING
        )
        return tuple(_record(row) for row in rows)

    def list_all(self) -> tuple[ItemLabelRecord, ...]:
        rows = self._collection.find({}, {"_id": 0}).sort(
            [("question_id", ASCENDING), ("item_id", ASCENDING)]
        )
        return tuple(_record(row) for row in rows)


def _document(record: ItemLabelRecord) -> dict[str, Any]:
    return {
        "question_id": record.question_id,
        "item_id": record.item_id,
        "purpose_match": record.purpose_match,
        "eligibility": record.eligibility,
        "reason": record.reason,
        "quotes": list(record.quotes),
        "missing_in_source": list(record.missing_in_source),
        "missing_in_profile": list(record.missing_in_profile),
        "origin": record.origin,
        "verified_by": record.verified_by,
        "verified_at": record.verified_at,
    }


def _record(row: dict[str, Any]) -> ItemLabelRecord:
    return ItemLabelRecord(
        question_id=row["question_id"],
        item_id=row["item_id"],
        purpose_match=row.get("purpose_match", "unknown"),
        eligibility=row.get("eligibility", "unknown"),
        reason=row.get("reason", ""),
        quotes=tuple(row.get("quotes", ())),
        missing_in_source=tuple(row.get("missing_in_source", ())),
        missing_in_profile=tuple(row.get("missing_in_profile", ())),
        origin=row.get("origin", "machine"),
        verified_by=row.get("verified_by"),
        verified_at=row.get("verified_at"),
        created_at=row.get("created_at"),
        updated_at=row.get("updated_at"),
    )
