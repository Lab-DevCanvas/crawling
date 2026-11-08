"""
질문·후보 저장소의 계약.

**Mongo에는 스키마가 없다.** 정답집이 파일이던 동안에는 읽는 시점에 중복 id를 거절했는데, 그
거절이 저절로 옮겨 오지 않는다. 그래서 이 파일이 고정하는 것은 유일 인덱스가 실제로 걸려 있는지,
그리고 후보가 **지워지거나 출처를 잃지 않는지**다.
"""

from __future__ import annotations

from datetime import UTC, datetime

import mongomock
import pytest

from src.core.types.golden import Candidate, Question
from src.infra.repositories.golden_authoring_repository import (
    CandidateRepository,
    QuestionExists,
    QuestionRepository,
)

NOW = datetime(2026, 11, 9, 9, 0, tzinfo=UTC)


@pytest.fixture
def db():
    return mongomock.MongoClient()["workbench_test"]


def _question(**changed) -> Question:
    fields: dict = {
        "question_id": "q1",
        "text": "질문",
        "intent": "의도",
        "author": "kim",
    }
    fields.update(changed)
    return Question(**fields)


def test_a_question_round_trips(db):
    repository = QuestionRepository(db)

    repository.add(_question(expects_empty=True, gating=False))
    found = repository.get("q1")

    assert found is not None
    assert (found.text, found.intent, found.author) == ("질문", "의도", "kim")
    assert (found.status, found.gating, found.expects_empty) == ("draft", False, True)
    assert found.created_at is not None


def test_the_same_question_id_is_refused(db):
    """중복 질문이 들어오면 지표가 같은 질문을 두 번 세어 재현율을 부풀린다."""
    repository = QuestionRepository(db)
    repository.add(_question())

    with pytest.raises(QuestionExists):
        repository.add(_question(text="다른 문구"))


def test_replacing_keeps_the_identifier_and_records_when(db):
    repository = QuestionRepository(db)
    repository.add(_question())

    repository.replace(_question(status="approved", promoted_by="lee", updated_by="lee"))
    found = repository.get("q1")

    assert found is not None
    assert (found.status, found.promoted_by) == ("approved", "lee")
    assert found.updated_at is not None


def test_questions_are_listed_by_status(db):
    repository = QuestionRepository(db)
    repository.add(_question(question_id="a"))
    repository.add(_question(question_id="b", status="approved"))
    repository.add(_question(question_id="c", status="retired"))

    assert [q.question_id for q in repository.list_by_status("draft")] == ["a"]
    assert {q.question_id for q in repository.list_by_status("draft", "approved")} == {"a", "b"}
    assert len(repository.list_by_status()) == 3


def _candidate(**changed) -> Candidate:
    fields: dict = {
        "question_id": "q1",
        "item_id": "linkareer:123",
        "origin": "machine",
        "added_by": "제안",
        "added_at": NOW,
    }
    fields.update(changed)
    return Candidate(**fields)


def test_a_candidate_round_trips(db):
    repository = CandidateRepository(db)

    repository.add(_candidate(title="데이터 공모전", source="linkareer"))
    [found] = repository.list_for_question("q1")

    assert (found.item_id, found.origin, found.title) == (
        "linkareer:123",
        "machine",
        "데이터 공모전",
    )


def test_the_same_item_is_not_added_twice_and_keeps_the_first_origin(db):
    """기계가 뽑은 뒤 사람이 같은 항목을 담는 일이 정상이다.

    그때 먼저 담긴 출처를 지우면 "기계가 그것을 찾았는가"를 나중에 가릴 수 없다 — 그 구별이
    재현율이 좋아진 이유를 설명하는 유일한 근거다.
    """
    repository = CandidateRepository(db)
    repository.add(_candidate(origin="machine", added_by="제안"))

    repository.add(_candidate(origin="human", added_by="kim"))

    [found] = repository.list_for_question("q1")
    assert (found.origin, found.added_by) == ("machine", "제안")
    assert repository.count_for_question("q1") == 1


def test_candidates_cannot_be_deleted_through_this_port():
    """사람이 담은 후보를 지우면 '그 사람이 정답이라 보았다'는 기록이 사라진다.

    잘못 담았으면 X로 판정한다 — 그쪽이 기록을 남기면서 같은 일을 한다.
    """
    assert not [name for name in dir(CandidateRepository) if "delete" in name or "remove" in name]


def test_the_unique_indexes_are_actually_declared(db):
    """유일 인덱스가 없으면 서비스를 거치지 않는 쓰기로 중복이 들어온다."""
    QuestionRepository(db)
    CandidateRepository(db)

    assert "uniq_question_id" in db["evaluation_questions"].index_information()
    assert "uniq_question_item" in db["evaluation_candidates"].index_information()
