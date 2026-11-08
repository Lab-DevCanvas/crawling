"""
작업대 서비스의 계약 — 질문을 쓰고 올리고, 후보를 담고, 판정을 매기는 흐름.

이 파일이 고정하는 것은 **목적이 지켜지는가**다. 한 사람이 질문과 정답을 다 만들 수 없어야 하고,
기계가 못 찾는 정답이 들어올 길이 있어야 하고, 후보의 출처가 남아야 한다. 근거는
docs/evaluation-workbench-plan.md 1·4.4·4.5절.
"""

from __future__ import annotations

from datetime import UTC, datetime

import mongomock
import pytest

from src.api.services.workbench_service import WorkbenchError, WorkbenchService
from src.infra.repositories.golden_authoring_repository import (
    CandidateRepository,
    QuestionRepository,
)
from src.infra.repositories.judgement_repository import JudgementRepository
from src.infra.repositories.raw_sweep_repository import RawSweepRepository
from src.shared.config.judgement_scales import active_scale

NOW = datetime(2026, 11, 9, 9, 0, tzinfo=UTC)


@pytest.fixture
def db():
    database = mongomock.MongoClient()["workbench_test"]
    database["raw_linkareer"].insert_one(
        {"source_native_id": "1", "title": "청년 전세 지원 사업", "summary": "서울 청년 주택"}
    )
    database["raw_allcon"].insert_one(
        {"source_native_id": "9", "title": "디자인 공모전", "summary": "대학생 대상"}
    )
    return database


@pytest.fixture
def service(db) -> WorkbenchService:
    return WorkbenchService(
        questions=QuestionRepository(db),
        candidates=CandidateRepository(db),
        judgements=JudgementRepository(db),
        sweep=RawSweepRepository(db),
        scale=active_scale(),
        now=lambda: NOW,
    )


def _write(service: WorkbenchService, *, author: str = "kim", gating: bool = True):
    return service.create_question(
        text="청년 주택 청약이나 전세 지원 정책이 있어?",
        intent="주거 지원을 묻는 질문에서 주택 정책이 빠지지 않는지 본다",
        author=author,
        gating=gating,
    )


def test_a_question_starts_as_a_draft(service):
    """쓴 즉시 기준이 되면 한 사람의 편견이 그대로 정답집이 된다."""
    question = _write(service)

    assert question.status == "draft"
    assert question.question_id.startswith("q-")
    assert question.created_at == NOW


def test_a_question_without_intent_is_refused(service):
    """의도가 없으면 판정이 갈릴 때 질문의 모호함인지 판단의 차이인지 가릴 수 없다."""
    with pytest.raises(WorkbenchError, match="드러내려는지"):
        service.create_question(text="질문", intent="  ", author="kim")


def test_the_author_cannot_promote_their_own_question(service):
    question = _write(service, author="kim")

    with pytest.raises(WorkbenchError, match="작성자"):
        service.promote_question(question.question_id, by="KIM ")


def test_someone_else_promotes_and_the_moment_is_recorded(service):
    question = _write(service, author="kim")

    promoted = service.promote_question(question.question_id, by="lee")

    assert (promoted.status, promoted.promoted_by, promoted.promoted_at) == ("approved", "lee", NOW)


def test_retiring_keeps_the_reason(service):
    question = _write(service)

    retired = service.retire_question(question.question_id, by="kim", reason="중복이다")

    assert (retired.status, retired.retired_reason) == ("retired", "중복이다")


def test_the_machine_sweeps_the_raw_ledger_not_the_index(service):
    """색인으로 뽑으면 기계가 못 찾는 것은 후보가 되지 못하고, 그 결함이 정답집에서 사라진다."""
    question = _write(service)

    added = service.propose_candidates(question.question_id)

    detail = service.question_detail(question.question_id)
    assert added == 1
    assert [candidate.item_id for candidate in detail.candidates] == ["linkareer:1"]


def test_a_person_can_add_what_the_machine_missed(service):
    """기계가 못 찾는 정답이 정답집에 들어오는 **유일한 길**이다."""
    question = _write(service)
    service.propose_candidates(question.question_id)

    service.add_candidate(
        question.question_id,
        item_id="allcon:9",
        title="디자인 공모전",
        source="allcon",
        by="kim",
    )

    detail = service.question_detail(question.question_id)
    assert {candidate.item_id for candidate in detail.candidates} == {"linkareer:1", "allcon:9"}


def test_the_first_origin_survives(service, db):
    """사람이 같은 항목을 담아도 "기계가 그것을 찾았다"는 기록이 남아야 한다."""
    question = _write(service)
    service.propose_candidates(question.question_id)

    service.add_candidate(
        question.question_id, item_id="linkareer:1", title="x", source="linkareer", by="kim"
    )

    [stored] = CandidateRepository(db).list_for_question(question.question_id)
    assert (stored.origin, stored.added_by) == ("machine", "제안")


def test_judging_an_item_that_is_not_a_candidate_is_refused(service):
    question = _write(service)

    with pytest.raises(WorkbenchError, match="후보가 아닙니다"):
        service.judge(
            question.question_id,
            item_id="linkareer:999",
            value="O",
            rationale="이유",
            judged_by="kim",
        )


def test_a_judgement_shows_up_as_settled(service):
    question = _write(service)
    service.propose_candidates(question.question_id)

    service.judge(
        question.question_id,
        item_id="linkareer:1",
        value="O",
        rationale="청년 전세 지원이라 질문에 맞는다",
        judged_by="kim",
    )

    [candidate] = service.question_detail(question.question_id).candidates
    assert candidate.state == "settled"
    assert candidate.judgements[0].rationale.startswith("청년")


def test_two_people_disagreeing_is_kept_as_a_conflict(service):
    """갈린 항목은 질문이 모호하다는 신호다 — 덮어쓰면 그 신호가 사라진다."""
    question = _write(service)
    service.propose_candidates(question.question_id)
    for who, value in (("kim", "O"), ("lee", "X")):
        service.judge(
            question.question_id,
            item_id="linkareer:1",
            value=value,
            rationale="판단",
            judged_by=who,
        )

    [candidate] = service.question_detail(question.question_id).candidates
    assert candidate.state == "conflicted"
    assert service.overview(viewer="kim").conflicts == 1


def test_the_overview_shows_what_is_left(service):
    """첫 화면에 진행도가 없으면 팀원이 무엇을 해야 하는지 알 수 없다."""
    mine = _write(service, author="kim")
    theirs = _write(service, author="lee", gating=False)
    service.promote_question(theirs.question_id, by="kim")

    overview = service.overview(viewer="kim")

    assert overview.panel_only_approved == 1
    assert overview.gating_approved == 0
    assert overview.drafts == 1
    # 내 초안은 내가 올릴 수 없으니 대기 목록에 들어가지 않는다.
    assert overview.promotion_queue == 0
    assert overview.target == 100
    assert mine.question_id in {row.question_id for row in service.list_questions(viewer="kim")}


def test_the_promotion_queue_holds_other_peoples_drafts(service):
    _write(service, author="lee")

    assert service.overview(viewer="kim").promotion_queue == 1
    [row] = service.list_questions(viewer="kim")
    assert row.promotable is True
