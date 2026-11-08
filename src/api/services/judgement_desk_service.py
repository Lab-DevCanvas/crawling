"""
JudgementDeskService — 판정 화면이 묻는 것(질문별 진행·항목별 상태)과 판정 추가.

역할/범위: 후보와 정답집에서 "무엇을 판정하는가"를, 저장소에서 "이미 무엇이 매겨졌는가"를 모아
화면이 쓸 모양으로 접는다. **지표는 계산하지 않는다** — 지표를 두 곳에서 계산하면 숫자가 어긋나기
시작하고, 지표는 사람이 누르는 회차가 계산한다(`docs/evaluation-platform.md` 5절). 여기 있는
세 개수(확정·충돌·미표시)는 "어디에 일이 남았는가"를 보이는 진행 표시일 뿐이다.

접는 규칙(충돌·사람별 마지막 판정)은 `src/core/services/evaluation/judgements.py`가 소유하므로
다시 구현하지 않고 `fold`를 부른다.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from src.core.ports.judgement_repository import JudgementRepositoryPort
from src.core.services.evaluation.desk_views import (
    CandidateView,
    QuestionProgress,
    QuestionView,
    State,
)
from src.core.services.evaluation.judgements import FoldedQuestion, Judgement, fold
from src.shared.config.golden_candidates import Candidate, CandidateQuestion
from src.shared.config.golden_set import (
    LABEL_IRRELEVANT,
    LABEL_RELEVANT,
    LABEL_UNJUDGED,
    GoldenQuestion,
)
from src.shared.config.judgement_scales import Scale
from src.shared.errors.evaluation import JudgementQuestionNotFoundError, JudgementRejectedError


@dataclass(frozen=True)
class _Question:
    id: str
    text: str
    candidates: tuple[Candidate, ...]
    golden_labels: dict[str, str]


class JudgementDeskService:
    def __init__(
        self,
        repository: JudgementRepositoryPort,
        *,
        scale: Scale,
        golden: Callable[[], tuple[GoldenQuestion, ...]],
        candidates: Callable[[], tuple[CandidateQuestion, ...]],
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self._repository = repository
        self._scale = scale
        self._golden = golden
        self._candidates = candidates
        self._now = now

    @property
    def scale(self) -> Scale:
        return self._scale

    def list_questions(self) -> list[QuestionProgress]:
        folded = {f.question_id: f for f in fold(self._repository.list_all(), scale=self._scale)}
        progress: list[QuestionProgress] = []
        for question in self._questions().values():
            ids = {candidate.id for candidate in question.candidates}
            state = folded.get(question.id)
            settled = len(ids & state.settled()) if state else 0
            conflicted = len(ids & state.conflicted) if state else 0
            progress.append(
                QuestionProgress(
                    id=question.id,
                    text=question.text,
                    candidates=len(ids),
                    settled=settled,
                    conflicted=conflicted,
                    unmarked=len(ids) - settled - conflicted,
                )
            )
        return progress

    def get_question(self, question_id: str) -> QuestionView:
        question = self._find(question_id)
        judgements = self._repository.list_for_question(question_id)
        folded = _fold_one(judgements, question_id, self._scale)
        by_item: dict[str, list[Judgement]] = {}
        for judgement in judgements:
            by_item.setdefault(judgement.item_id, []).append(judgement)
        views = tuple(
            CandidateView(
                item_id=candidate.id,
                source=candidate.source,
                title=candidate.title,
                state=_state_of(candidate.id, folded),
                golden_label=question.golden_labels.get(candidate.id),
                judgements=tuple(by_item.get(candidate.id, ())),
            )
            for candidate in question.candidates
        )
        return QuestionView(id=question.id, text=question.text, candidates=views)

    def add_judgement(
        self, *, question_id: str, item_id: str, value: str, rationale: str, judged_by: str
    ) -> State:
        question = self._find(question_id)
        if item_id not in {candidate.id for candidate in question.candidates}:
            # 오타난 항목 id를 담으면 그 판정은 어느 화면에도 보이지 않는 채 정답집 후보로 남는다.
            raise JudgementRejectedError(
                f"항목 '{item_id}'은(는) 질문 '{question_id}'의 후보가 아닙니다."
            )
        if value not in self._scale.values:
            raise JudgementRejectedError(
                f"값 {value!r}은(는) 척도 '{self._scale.name}'에 없습니다 — "
                f"쓸 수 있는 값: {', '.join(self._scale.values)}"
            )
        if not rationale.strip():
            raise JudgementRejectedError("사유가 비어 있습니다 — 왜 그렇게 판정했는지 적어 주세요.")
        if not judged_by.strip():
            raise JudgementRejectedError("판정자 이름이 비어 있습니다.")
        try:
            self._repository.add(
                Judgement(
                    question_id=question_id,
                    item_id=item_id,
                    scale=self._scale.name,
                    value=value,
                    rationale=rationale.strip(),
                    judged_by=judged_by.strip(),
                    judged_at=self._now(),
                )
            )
        except ValueError as exc:
            # 척도 오류도 ValueError다. 앞의 검사를 지나친 거절이 저장소에서 올 수 있다.
            raise JudgementRejectedError(str(exc)) from exc
        folded = _fold_one(
            self._repository.list_for_question(question_id), question_id, self._scale
        )
        return _state_of(item_id, folded)

    def _questions(self) -> dict[str, _Question]:
        """정답집 질문이 먼저이고, 후보 파일에만 있는 질문이 그 뒤에 온다."""
        merged: dict[str, _Question] = {}
        candidate_files = {q.id: q for q in self._candidates()}
        for golden in self._golden():
            labels = {
                **dict.fromkeys(golden.relevant, LABEL_RELEVANT),
                **dict.fromkeys(golden.irrelevant, LABEL_IRRELEVANT),
                **dict.fromkeys(golden.unjudged, LABEL_UNJUDGED),
            }
            found = candidate_files.get(golden.id)
            items = {c.id: c for c in (found.candidates if found else ())}
            for item_id in labels:
                items.setdefault(item_id, Candidate(id=item_id, source="", title=""))
            merged[golden.id] = _Question(golden.id, golden.text, tuple(items.values()), labels)
        for question in candidate_files.values():
            merged.setdefault(
                question.id, _Question(question.id, question.text, question.candidates, {})
            )
        return merged

    def _find(self, question_id: str) -> _Question:
        question = self._questions().get(question_id)
        if question is None:
            raise JudgementQuestionNotFoundError(question_id)
        return question


def _fold_one(judgements: list[Judgement], question_id: str, scale: Scale) -> FoldedQuestion | None:
    for folded in fold(judgements, scale=scale):
        if folded.question_id == question_id:
            return folded
    return None


def _state_of(item_id: str, folded: FoldedQuestion | None) -> State:
    if folded is None:
        return "unmarked"
    if item_id in folded.conflicted:
        return "conflicted"
    if item_id in folded.settled():
        return "settled"
    return "unmarked"
