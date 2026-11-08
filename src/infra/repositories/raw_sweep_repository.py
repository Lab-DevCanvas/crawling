"""
RawSweepRepository — 원본 수집문서(`raw_<source>`)를 어휘로 훑는 **읽기 전용** 접근 지점.

역할/범위: 질의를 만들어 돌리고 필요한 필드만 가져온다. 무엇을 좋은 후보로 보는지(순위)는
`src/core/services/evaluation/candidate_terms.py`가 소유한다 — 저장 기술이 바뀌어도 그 판단은
같아야 한다.

**쓰기 메서드를 두지 않는다.** 작업대가 원장을 고치는 일이 원리적으로 불가능해야 하고, 그
사실은 메서드가 없는 것으로 지켜진다.
"""

from typing import Any

from pymongo.database import Database

from src.collectors.registry import SOURCE_REGISTRY
from src.core.services.evaluation.candidate_terms import TEXT_FIELDS, RawMatch, pattern


class RawSweepRepository:
    def __init__(self, db: Database):
        self._db = db

    def sweep(self, terms: list[str], *, limit_per_source: int) -> list[RawMatch]:
        """용어 하나라도 맞는 문서를 소스마다 상한까지 가져온다.

        상한을 소스마다 두는 이유: 한 소스가 전부 가져가면 다른 소스의 항목이 후보에서
        사라지고, 그러면 "그 소스를 못 찾는다"는 결함이 정답집에서 보이지 않는다. 메모리도
        상한으로 묶인다.
        """
        if not terms:
            return []
        query = {
            "$or": [
                {field: {"$regex": pattern(term), "$options": "i"}}
                for field in TEXT_FIELDS
                for term in terms
            ]
        }
        projection: dict[str, Any] = {
            "_id": 0,
            "source_native_id": 1,
            **dict.fromkeys(TEXT_FIELDS, 1),
        }
        found: list[RawMatch] = []
        for source in sorted(SOURCE_REGISTRY):
            rows = self._db[f"raw_{source}"].find(query, projection).limit(limit_per_source)
            for row in rows:
                native_id = row.get("source_native_id")
                if native_id is None:
                    continue
                found.append(
                    RawMatch(
                        source=source,
                        native_id=str(native_id),
                        title=str(row.get("title") or ""),
                        haystack=" ".join(str(row.get(name) or "") for name in TEXT_FIELDS),
                    )
                )
        return found
