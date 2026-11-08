"""
JudgementRepository — `evaluation_judgements` 컬렉션의 유일한 데이터 접근 지점.

역할/범위: 사람이 매긴 판정을 **추가만** 하고 읽는다. 접는 규칙(충돌·사람별 마지막 판정)은
`src/core/services/evaluation/judgements.py`가, 척도의 값은 `pipelines/judgement_scales.toml`이
소유한다. 여기는 담는 자리일 뿐이다.

## 보관 기간을 두지 않는다

수집 실패 기록(`collection_failure_repository.py`)은 TTL로 만료되지만 판정은 **정답지**다. 기록이
지워지면 정답집을 다시 만들 수 없고, 석 달 뒤에 "왜 X인가"를 되짚을 근거(사유)도 함께 사라진다.
그래서 TTL 인덱스를 만들지 않는다.

## 담기 전에 거절하는 것

- 척도 밖의 값: 저장되면 그 항목이 적합으로도 부적합으로도 세어지지 않아 모든 지표의 분모에서
  조용히 사라진다.
- 빈 사유: 사유 없는 판정은 틀렸는지 확인할 방법이 없는 정답이 된다.
- 빈 판정자: 갈린 의견이 누구 사이의 일인지, 같은 사람의 번복인지 가릴 수 없다.
"""

from datetime import UTC
from typing import Any

from pymongo.database import Database

from src.core.services.evaluation.judgements import Judgement
from src.shared.config.judgement_scales import active_scale

#: 컬렉션 이름. 상수로 뽑아 두는 이유: 덤프와 이전 스크립트가 같은 이름을 **다시 적지 않게**
#: 한다 — 두 곳에 적힌 이름은 한쪽만 바뀐다.
JUDGEMENTS = "evaluation_judgements"


class JudgementRepository:
    def __init__(self, db: Database):
        self._collection = db[JUDGEMENTS]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        # 질문 하나의 판정을 항목·시각순으로 읽는다(list_for_question, 표시 화면의 한 질문 보기).
        self._collection.create_index(
            [("question_id", 1), ("item_id", 1), ("judged_at", 1)],
            name="idx_question_item_time",
        )
        # 판정자별로 최근에 무엇을 매겼는지 본다(화면의 "내가 매긴 것" 되짚기).
        self._collection.create_index([("judged_by", 1), ("judged_at", -1)], name="idx_judge_time")

    def add(self, judgement: Judgement) -> None:
        """판정 하나를 덧붙인다. 이미 있는 판정은 고치지도 지우지도 않는다."""
        scale = active_scale()
        # 척도 밖의 값이면 JudgementScaleError를 그대로 올린다.
        scale.is_positive(judgement.value)
        if judgement.scale != scale.name:
            raise ValueError(
                f"판정의 척도 '{judgement.scale}'가 지금 쓰는 척도 '{scale.name}'와 다르다"
            )
        if not judgement.rationale.strip():
            raise ValueError("사유가 비어 있는 판정은 담지 않는다")
        if not judgement.judged_by.strip():
            raise ValueError("판정자가 비어 있는 판정은 담지 않는다")
        self._collection.insert_one(
            {
                "question_id": judgement.question_id,
                "item_id": judgement.item_id,
                "scale": judgement.scale,
                "value": judgement.value,
                "rationale": judgement.rationale,
                "judged_by": judgement.judged_by,
                "judged_at": judgement.judged_at,
            }
        )

    def list_for_question(self, question_id: str) -> list[Judgement]:
        return self._read({"question_id": question_id})

    def list_all(self) -> list[Judgement]:
        return self._read({})

    def question_ids(self) -> list[str]:
        return sorted(self._collection.distinct("question_id"))

    def _read(self, query: dict[str, Any]) -> list[Judgement]:
        # 같은 시각이면 나중에 들어온 것이 뒤에 오도록 _id를 보조 키로 둔다.
        cursor = self._collection.find(query).sort([("judged_at", 1), ("_id", 1)])
        return [_to_judgement(doc) for doc in cursor]


def _to_judgement(doc: dict[str, Any]) -> Judgement:
    judged_at = doc["judged_at"]
    # Mongo는 시각을 시간대 없이 돌려준다. 저장은 UTC로 했으므로 다시 붙여야 비교가 맞다.
    if judged_at.tzinfo is None:
        judged_at = judged_at.replace(tzinfo=UTC)
    return Judgement(
        question_id=doc["question_id"],
        item_id=doc["item_id"],
        scale=doc["scale"],
        value=doc["value"],
        rationale=doc["rationale"],
        judged_by=doc["judged_by"],
        judged_at=judged_at,
    )
