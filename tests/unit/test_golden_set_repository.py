"""
평가가 읽는 정답집이 **질문과 판정에서** 만들어지는지 본다.

고정하는 것 셋 — 초안과 폐기는 빠지는가, 갈린 항목이 "정해지지 않음"으로 가는가, 그리고
**후보는 입력이 아닌가**. 마지막 것이 없으면 평가가 자기 출력을 자기 정답으로 채점한다.
"""

from __future__ import annotations

from datetime import UTC, datetime

import mongomock
import pytest

from src.core.services.evaluation.judgements import Judgement
from src.core.types.golden import Candidate, Question
from src.infra.repositories.golden_authoring_repository import (
    CandidateRepository,
    QuestionRepository,
)
from src.infra.repositories.golden_set_repository import GoldenSetRepository
from src.infra.repositories.judgement_repository import JudgementRepository
from src.shared.config.judgement_scales import active_scale

NOW = datetime(2026, 11, 9, 9, 0, tzinfo=UTC)


@pytest.fixture
def db():
    return mongomock.MongoClient()["golden_test"]


def _question(db, question_id: str, *, status: str = "approved", **changed) -> None:
    fields: dict = {
        "question_id": question_id,
        "text": "질문 " + question_id,
        "intent": "의도",
        "author": "kim",
        "status": status,
    }
    fields.update(changed)
    QuestionRepository(db).add(Question(**fields))


def _judge(db, question_id: str, item_id: str, value: str, by: str) -> None:
    JudgementRepository(db).add(
        Judgement(
            question_id=question_id,
            item_id=item_id,
            scale=active_scale().name,
            value=value,
            rationale="이유",
            judged_by=by,
            judged_at=NOW,
        )
    )


def test_only_approved_questions_are_read(db):
    """초안은 아직 아무도 보지 않은 것이고, 폐기된 질문은 지표에서 빠진다."""
    _question(db, "a", status="approved")
    _question(db, "b", status="draft")
    _question(db, "c", status="retired")

    assert [q.id for q in GoldenSetRepository(db).rag_questions()] == ["a"]


def test_judgements_become_the_labels(db):
    _question(db, "a", expects_empty=True, gating=False)
    _judge(db, "a", "x:1", "O", "kim")
    _judge(db, "a", "x:2", "X", "kim")

    [question] = GoldenSetRepository(db).rag_questions()

    assert question.relevant == {"x:1"}
    assert question.irrelevant == {"x:2"}
    assert (question.expects_empty, question.gating) == (True, False)


def test_a_disagreement_is_not_an_answer(db):
    """갈린 항목은 적합도 부적합도 아니다 — 정해지지 않은 쪽으로 간다."""
    _question(db, "a")
    _judge(db, "a", "x:1", "O", "kim")
    _judge(db, "a", "x:1", "X", "lee")

    [question] = GoldenSetRepository(db).rag_questions()

    assert question.unjudged == {"x:1"}
    assert not question.relevant and not question.irrelevant


def test_candidates_are_not_an_input(db):
    """기계가 뽑은 후보가 그대로 정답이 되면 평가가 자기 출력을 자기 정답으로 채점한다."""
    _question(db, "a")
    CandidateRepository(db).add(
        Candidate(question_id="a", item_id="x:9", origin="machine", added_by="제안")
    )

    [question] = GoldenSetRepository(db).rag_questions()

    assert not (question.relevant | question.irrelevant | question.unjudged)


def test_a_question_without_judgements_has_empty_labels(db):
    """판정이 없는 질문은 빈 표를 갖는다 — 그 구멍의 크기는 미판정 지표가 말한다."""
    _question(db, "a")

    [question] = GoldenSetRepository(db).rag_questions()

    assert not question.relevant and not question.irrelevant and not question.unjudged
