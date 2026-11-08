"""
작업대의 조정 — 질문을 쓰고 올리고, 후보를 담고, 판정을 매긴다.

역할/범위: Port를 엮어 화면이 쓸 값으로 만든다. 전이 규칙은
`src/core/services/evaluation/questions.py`, 접기 규칙은 `judgements.py`, 용어·순위는
`candidate_terms.py`, 척도의 값은 선언이 소유한다. **여기서 지표를 계산하지 않는다** — 지표가
화면과 회차 두 곳에서 계산되면 숫자가 어긋나기 시작한다.

## 시각을 주입받는다

`now`를 인자로 받는 이유: 여기서 시계를 읽으면 같은 입력에 같은 출력을 내지 않아, 전이를
고정하는 시험이 시계에 걸린다. 운영 조립은 `datetime.now`를 넘긴다.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from src.core.services.evaluation import questions as rules
from src.core.services.evaluation.candidate_terms import extract_terms, rank
from src.core.services.evaluation.desk_views import (
    CandidateView,
    Overview,
    QuestionRow,
    QuestionView,
    State,
)
from src.core.services.evaluation.judgements import FoldedQuestion, Judgement, fold, person
from src.core.types.golden import GOLDEN_SET_TARGET, Candidate, Question
from src.shared.config.judgement_scales import Scale
from src.shared.errors.base import ValidationError

#: 한 번의 제안이 담는 후보 수의 상한. 사람이 **전부** 보아야 하므로 많을수록 좋은 것이 아니다 —
#: 표시되지 않은 후보는 미판정으로 남아 덮개만 깎는다.
PROPOSAL_LIMIT = 30


class WorkbenchError(ValidationError):
    """작업대가 받을 수 없는 요청.

    `ValidationError`를 상속하는 이유: 요청 자체는 파싱됐고 **도메인 규칙이 거절**한 것이다.
    `AppError`를 직접 상속하지 않는 것은 그 파일이 적어 둔 규칙이다. 코드만 따로 두어 화면이
    "작업대가 거절했다"를 가릴 수 있게 한다.
    """

    code = "WORKBENCH_REJECTED"


class WorkbenchService:
    def __init__(
        self,
        *,
        questions,
        candidates,
        judgements,
        sweep,
        scale: Scale,
        now: Callable[[], datetime] | None = None,
    ):
        self._questions = questions
        self._candidates = candidates
        self._judgements = judgements
        self._sweep = sweep
        self._scale = scale
        self._now = now or (lambda: datetime.now(UTC))

    # --- 질문 ---

    def create_question(
        self,
        *,
        text: str,
        intent: str,
        author: str,
        gating: bool = True,
        expects_empty: bool = False,
    ) -> Question:
        """초안을 하나 만든다. 올리는 일은 다른 사람이 한다."""
        if not text.strip():
            raise WorkbenchError("질문 문구를 적어야 합니다.")
        if not intent.strip():
            raise WorkbenchError("이 질문으로 무엇을 드러내려는지 적어야 합니다.")
        if not author.strip():
            raise WorkbenchError("이름을 적어야 합니다.")
        question = Question(
            # 사람이 읽을 수 있는 이름을 짓지 않는 이유: 질문 문구가 한국어라 그것으로 만든
            # 식별자는 읽기도 어렵고 겹치기도 쉽다. 화면은 문구로 질문을 가리킨다.
            question_id=f"q-{uuid.uuid4().hex[:8]}",
            text=text.strip(),
            intent=intent.strip(),
            author=author.strip(),
            gating=gating,
            expects_empty=expects_empty,
            created_at=self._now(),
        )
        self._questions.add(question)
        return question

    def promote_question(self, question_id: str, *, by: str) -> Question:
        question = self._require(question_id)
        try:
            promoted = rules.promote(question, by=by)
        except rules.QuestionRuleError as exc:
            raise WorkbenchError(str(exc)) from exc
        import dataclasses

        promoted = dataclasses.replace(promoted, promoted_at=self._now())
        self._questions.replace(promoted)
        return promoted

    def retire_question(self, question_id: str, *, by: str, reason: str) -> Question:
        question = self._require(question_id)
        try:
            retired = rules.retire(question, by=by, reason=reason)
        except rules.QuestionRuleError as exc:
            raise WorkbenchError(str(exc)) from exc
        self._questions.replace(retired)
        return retired

    def rewrite_question(self, question_id: str, *, by: str, text: str, intent: str) -> Question:
        question = self._require(question_id)
        try:
            changed = rules.rewrite(question, by=by, text=text, intent=intent)
        except rules.QuestionRuleError as exc:
            raise WorkbenchError(str(exc)) from exc
        self._questions.replace(changed)
        return changed

    # --- 목록과 진행도 ---

    def list_questions(self, *, viewer: str) -> tuple[QuestionRow, ...]:
        """질문 전부를 진행 수와 함께. 폐기된 것도 보인다 — 왜 버렸는지 되짚을 수 있어야 한다."""
        folded = {entry.question_id: entry for entry in self._folded()}
        rows = []
        for question in self._questions.list_by_status():
            rows.append(self._row(question, folded.get(question.question_id), viewer=viewer))
        return tuple(rows)

    def overview(self, *, viewer: str) -> Overview:
        """첫 화면의 진행도 — 목표 대비 어디까지 왔는가, 무엇이 남았는가."""
        all_questions = self._questions.list_by_status()
        approved = [q for q in all_questions if q.status == "approved"]
        drafts = [q for q in all_questions if q.status == "draft"]
        conflicts = sum(len(entry.conflicted) for entry in self._folded())
        return Overview(
            gating_approved=sum(1 for q in approved if q.gating),
            panel_only_approved=sum(1 for q in approved if not q.gating),
            drafts=len(drafts),
            promotion_queue=sum(1 for q in drafts if rules.promotable_by(q, viewer=viewer)),
            conflicts=conflicts,
            target=GOLDEN_SET_TARGET,
        )

    def question_detail(self, question_id: str) -> QuestionView:
        """질문 하나와 그 후보들의 상태. 판정 화면이 읽는다."""
        question = self._require(question_id)
        judgements = self._judgements.list_for_question(question_id)
        by_item: dict[str, list[Judgement]] = {}
        for judgement in judgements:
            by_item.setdefault(judgement.item_id, []).append(judgement)
        # 한 질문의 판정만 넘기므로 접힌 결과는 하나 또는 없다. 풀어 쓰는 이유: 똑똑한 한 줄은
        # 접기가 둘을 돌려주게 되는 날 조용히 깨진다.
        folded_entries = fold(judgements, scale=self._scale)
        folded = folded_entries[0] if folded_entries else None
        views = tuple(
            CandidateView(
                item_id=candidate.item_id,
                source=candidate.source or "",
                title=candidate.title or candidate.item_id,
                state=_state(candidate.item_id, folded),
                # 파일 정답집의 표는 더 이상 없다 — 정답집의 입력은 판정뿐이다.
                golden_label=None,
                judgements=tuple(by_item.get(candidate.item_id, ())),
            )
            for candidate in self._candidates.list_for_question(question_id)
        )
        return QuestionView(id=question.question_id, text=question.text, candidates=views)

    # --- 후보 ---

    def propose_candidates(self, question_id: str, *, limit: int = PROPOSAL_LIMIT) -> int:
        """질문의 낱말로 **원본 원장**을 훑어 후보를 담는다. 담은 수를 돌려준다."""
        question = self._require(question_id)
        terms = extract_terms(question.text)
        if not terms:
            raise WorkbenchError("질문에서 훑을 낱말을 찾지 못했습니다.")
        found = self._sweep.sweep(terms, limit_per_source=limit)
        added = 0
        for ranked in rank(found, terms, limit=limit):
            before = self._candidates.count_for_question(question_id)
            self._candidates.add(
                Candidate(
                    question_id=question_id,
                    item_id=ranked.item_id,
                    origin="machine",
                    added_by="제안",
                    title=ranked.title,
                    source=ranked.source,
                    added_at=self._now(),
                )
            )
            added += self._candidates.count_for_question(question_id) - before
        return added

    def add_candidate(
        self, question_id: str, *, item_id: str, title: str, source: str, by: str
    ) -> None:
        """사람이 데이터를 보다가 담는다 — 기계가 못 찾는 정답이 들어오는 유일한 길이다."""
        self._require(question_id)
        if not item_id.strip() or not by.strip():
            raise WorkbenchError("항목과 이름이 필요합니다.")
        self._candidates.add(
            Candidate(
                question_id=question_id,
                item_id=item_id.strip(),
                origin="human",
                added_by=by.strip(),
                title=title.strip() or None,
                source=source.strip() or None,
                added_at=self._now(),
            )
        )

    # --- 판정 ---

    def judge(
        self, question_id: str, *, item_id: str, value: str, rationale: str, judged_by: str
    ) -> None:
        """후보 하나에 값과 사유를 매긴다. 저장소는 덧붙이기만 하므로 덮어쓰지 않는다."""
        self._require(question_id)
        known = {candidate.item_id for candidate in self._candidates.list_for_question(question_id)}
        if item_id not in known:
            raise WorkbenchError(f"항목 '{item_id}'은(는) 이 질문의 후보가 아닙니다.")
        self._judgements.add(
            Judgement(
                question_id=question_id,
                item_id=item_id,
                scale=self._scale.name,
                value=value,
                rationale=rationale,
                judged_by=judged_by,
                judged_at=self._now(),
            )
        )

    @property
    def scale(self) -> Scale:
        """화면이 값 버튼을 그릴 척도. 화면이 값을 하드코딩하지 않게 서버가 넘긴다."""
        return self._scale

    # --- 안쪽 ---

    def _require(self, question_id: str) -> Question:
        question = self._questions.get(question_id)
        if question is None:
            raise WorkbenchError(f"질문 '{question_id}'을(를) 찾을 수 없습니다.")
        return question

    def _folded(self) -> tuple[FoldedQuestion, ...]:
        return fold(self._judgements.list_all(), scale=self._scale)

    def _row(
        self, question: Question, folded: FoldedQuestion | None, *, viewer: str
    ) -> QuestionRow:
        total = self._candidates.count_for_question(question.question_id)
        settled = len(folded.settled()) if folded else 0
        conflicted = len(folded.conflicted) if folded else 0
        return QuestionRow(
            question_id=question.question_id,
            text=question.text,
            intent=question.intent,
            status=question.status,
            author=question.author,
            gating=question.gating,
            expects_empty=question.expects_empty,
            candidates=total,
            settled=settled,
            conflicted=conflicted,
            unmarked=max(total - settled - conflicted, 0),
            promotable=rules.promotable_by(question, viewer=viewer) if viewer.strip() else False,
        )


def _state(item_id: str, folded: FoldedQuestion | None) -> State:
    if folded is None:
        return "unmarked"
    if item_id in folded.conflicted:
        return "conflicted"
    if item_id in folded.settled():
        return "settled"
    return "unmarked"


__all__ = ["PROPOSAL_LIMIT", "WorkbenchError", "WorkbenchService", "person"]
