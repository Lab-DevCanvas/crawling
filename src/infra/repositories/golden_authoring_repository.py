"""
질문·후보 저장소 — `evaluation_questions`와 `evaluation_candidates`의 유일한 데이터 접근 지점.

역할/범위: 담고 읽는다. 전이 규칙은 `src/core/services/evaluation/questions.py`가, 값의 범위는
`src/core/types/golden.py`가 소유한다. 판정은 별도 저장소(`judgement_repository.py`)가 맡고 **이
저장소는 판정을 보지 않는다** — 정답집의 입력은 판정뿐이고 후보는 입력이 아니라는 경계가 코드
수준에서도 갈려 있어야 한다(기계 출력이 자기 정답이 되는 것을 막는다).

## 왜 유일 인덱스를 여기서 선언하는가

**Mongo에는 스키마가 없다.** 정답집이 파일이던 동안에는 읽는 시점에 중복 id와 빠진 열을
거절했는데, 그 거절이 저절로 옮겨 오지 않는다. 서비스를 거치지 않는 쓰기(이관 스크립트, 콘솔)로
중복 질문이 들어오면 **지표가 같은 질문을 두 번 세어 재현율을 부풀린다.** 그래서 질문 id에 유일
인덱스를 걸고, 후보는 (질문, 항목) 짝에 건다.

## 보관 기간을 두지 않는다

판정과 같은 이유다 — 질문과 후보는 정답지의 일부이고, 지워지면 정답집을 다시 만들 수 없다.
"""

from datetime import UTC, datetime
from typing import Any

from pymongo import ASCENDING
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from src.core.types.golden import Candidate, Question, QuestionStatus

QUESTIONS = "evaluation_questions"
CANDIDATES = "evaluation_candidates"


class QuestionExists(Exception):
    """같은 식별자의 질문이 이미 있다."""


class QuestionMissing(Exception):
    """덮으려는 질문이 저장소에 없다 — 규칙이 통과시킨 전이가 닿을 대상이 사라진 상태다."""


class QuestionRepository:
    def __init__(self, db: Database):
        self._collection = db[QUESTIONS]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        # 중복 질문이 들어오면 지표가 같은 질문을 두 번 센다(머리말 참고).
        self._collection.create_index(
            [("question_id", ASCENDING)], unique=True, name="uniq_question_id"
        )
        # 화면의 기본 탭 둘이 이 조합으로 고른다 — 내 초안, 내가 올려 줄 차례.
        self._collection.create_index(
            [("status", ASCENDING), ("author", ASCENDING)], name="idx_status_author"
        )

    def add(self, question: Question) -> None:
        document = _question_document(question)
        # 부르는 쪽이 넣은 시각을 쓴다. 여기서 벽시계를 읽으면 주입한 시계가 조용히 버려지고,
        # **덤프를 되넣을 때 모든 질문의 작성 시각이 복구 시각으로 덮여** 작성 순서가 사라진다
        # (목록이 그 시각으로 정렬한다).
        document["created_at"] = question.created_at or datetime.now(UTC)
        try:
            self._collection.insert_one(document)
        except DuplicateKeyError as exc:
            raise QuestionExists(f"질문 '{question.question_id}'이 이미 있다") from exc

    def replace(self, question: Question) -> None:
        """바뀐 값으로 덮는다. 전이가 옳은지는 규칙이 판정한 뒤에 부른다.

        **덮을 대상이 없으면 말한다.** 조용히 넘기면 화면은 "올렸다"를 보여 주는데 저장소는
        그대로인 상태가 된다 — 사람이 같은 일을 다시 하지 않을 만큼만 그럴듯하게 틀린다.
        """
        result = self._collection.update_one(
            {"question_id": question.question_id},
            {"$set": {**_question_document(question), "updated_at": datetime.now(UTC)}},
        )
        if result.matched_count == 0:
            raise QuestionMissing(f"질문 '{question.question_id}'이 없다")

    def get(self, question_id: str) -> Question | None:
        found = self._collection.find_one({"question_id": question_id}, {"_id": 0})
        return _question(found) if found else None

    def list_by_status(self, *statuses: QuestionStatus) -> list[Question]:
        query: dict[str, Any] = {"status": {"$in": list(statuses)}} if statuses else {}
        rows = self._collection.find(query, {"_id": 0}).sort("created_at", ASCENDING)
        return [_question(row) for row in rows]


class CandidateRepository:
    def __init__(self, db: Database):
        self._collection = db[CANDIDATES]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        # 같은 항목을 두 번 담지 않는다 — 담으면 그 항목이 상위 k에서 두 자리를 차지한 것처럼
        # 세어질 수 있다.
        self._collection.create_index(
            [("question_id", ASCENDING), ("item_id", ASCENDING)],
            unique=True,
            name="uniq_question_item",
        )

    def add(self, candidate: Candidate) -> None:
        """이미 있는 짝이면 아무 일도 하지 않는다(Port의 계약 참고)."""
        try:
            self._collection.insert_one(
                {
                    "question_id": candidate.question_id,
                    "item_id": candidate.item_id,
                    "origin": candidate.origin,
                    "added_by": candidate.added_by,
                    "title": candidate.title,
                    "source": candidate.source,
                    "added_at": candidate.added_at or datetime.now(UTC),
                }
            )
        except DuplicateKeyError:
            return

    def list_for_question(self, question_id: str) -> list[Candidate]:
        rows = self._collection.find({"question_id": question_id}, {"_id": 0}).sort(
            "added_at", ASCENDING
        )
        return [
            Candidate(
                question_id=row["question_id"],
                item_id=row["item_id"],
                origin=row["origin"],
                added_by=row["added_by"],
                title=row.get("title"),
                source=row.get("source"),
                added_at=row.get("added_at"),
            )
            for row in rows
        ]

    def count_for_question(self, question_id: str) -> int:
        return self._collection.count_documents({"question_id": question_id})


def _question_document(question: Question) -> dict[str, Any]:
    return {
        "question_id": question.question_id,
        "text": question.text,
        "created_at": question.created_at,
        "intent": question.intent,
        "author": question.author,
        "status": question.status,
        "gating": question.gating,
        "expects_empty": question.expects_empty,
        "updated_by": question.updated_by,
        "promoted_by": question.promoted_by,
        "promoted_at": question.promoted_at,
        "retired_reason": question.retired_reason,
    }


def _question(row: dict[str, Any]) -> Question:
    return Question(
        question_id=row["question_id"],
        text=row["text"],
        intent=row.get("intent", ""),
        author=row["author"],
        status=row.get("status", "draft"),
        gating=row.get("gating", True),
        expects_empty=row.get("expects_empty", False),
        created_at=row.get("created_at"),
        updated_at=row.get("updated_at"),
        updated_by=row.get("updated_by"),
        promoted_by=row.get("promoted_by"),
        promoted_at=row.get("promoted_at"),
        retired_reason=row.get("retired_reason"),
    )
