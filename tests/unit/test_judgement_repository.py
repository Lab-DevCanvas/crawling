"""`JudgementRepository`의 담기 계약 테스트.

고정하는 것: 척도 밖의 값과 빈 사유·판정자가 저장소에 들어가지 않는 것(들어가면 정답집이 확인할 수
없는 답을 얼린다), 그리고 같은 항목의 판정이 **덮어써지지 않고 모두 남는 것**.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import mongomock
import pytest

from src.core.services.evaluation.judgements import Judgement, fold
from src.infra.repositories.judgement_repository import JudgementRepository
from src.shared.config.judgement_scales import JudgementScaleError, active_scale

NOW = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)


def _judgement(**overrides) -> Judgement:
    fields = {
        "question_id": "q1",
        "item_id": "a",
        "scale": active_scale().name,
        "value": "O",
        "rationale": "질문의 조건에 맞는다",
        "judged_by": "kim",
        "judged_at": NOW,
    }
    fields.update(overrides)
    return Judgement(**fields)


@pytest.fixture
def repository() -> JudgementRepository:
    return JudgementRepository(mongomock.MongoClient()["test_judgements"])


def test_a_value_outside_the_scale_is_rejected_and_not_stored(repository):
    with pytest.raises(JudgementScaleError):
        repository.add(_judgement(value="maybe"))

    assert repository.list_all() == []


@pytest.mark.parametrize("rationale", ["", "   "])
def test_a_judgement_without_a_rationale_is_rejected(repository, rationale):
    with pytest.raises(ValueError):
        repository.add(_judgement(rationale=rationale))

    assert repository.list_all() == []


def test_a_judgement_without_a_judge_is_rejected(repository):
    with pytest.raises(ValueError):
        repository.add(_judgement(judged_by="  "))

    assert repository.list_all() == []


def test_two_judgements_by_one_person_both_persist_and_the_later_one_wins(repository):
    repository.add(_judgement(value="X", judged_at=NOW))
    repository.add(_judgement(value="O", judged_at=NOW + timedelta(minutes=5)))

    stored = repository.list_for_question("q1")
    folded = fold(stored, scale=active_scale())

    assert [j.value for j in stored] == ["X", "O"]
    assert folded[0].relevant == {"a"}
    assert not folded[0].conflicted


def test_question_ids_lists_each_question_once(repository):
    repository.add(_judgement(question_id="q2"))
    repository.add(_judgement(question_id="q1", item_id="a"))
    repository.add(_judgement(question_id="q1", item_id="b"))

    assert repository.question_ids() == ["q1", "q2"]
    assert len(repository.list_for_question("q1")) == 2


def test_no_ttl_index_is_created():
    db = mongomock.MongoClient()["test_no_ttl"]
    JudgementRepository(db)

    info = db["evaluation_judgements"].index_information()

    assert not any("expireAfterSeconds" in spec for spec in info.values())
