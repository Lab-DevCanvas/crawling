"""
판정 화면 응답 변환기 — 서비스의 결과를 응답 모델로 옮기는 순수 함수.

역할/범위: 라우터는 응답 모델을 직접 만들지 않으므로 조립을 여기서 한다. 화면의 HTML은
`judgement_desk_page.py`가 소유한다.
"""

from __future__ import annotations

from src.api.schemas.judgement_desk import (
    CandidateState,
    JudgementCreatedResponse,
    JudgementEntry,
    QuestionDetailResponse,
    QuestionListResponse,
    QuestionSummary,
    ScaleResponse,
)
from src.core.services.evaluation.desk_views import QuestionProgress, QuestionView, State
from src.shared.config.judgement_scales import Scale


def to_scale_response(scale: Scale) -> ScaleResponse:
    return ScaleResponse(
        name=scale.name,
        values=list(scale.values),
        positive=[value for value in scale.values if value in scale.positive],
        description=scale.description,
    )


def to_question_list_response(
    scale: Scale, progress: list[QuestionProgress]
) -> QuestionListResponse:
    return QuestionListResponse(
        scale=to_scale_response(scale),
        questions=[
            QuestionSummary(
                id=item.id,
                text=item.text,
                candidates=item.candidates,
                settled=item.settled,
                conflicted=item.conflicted,
                unmarked=item.unmarked,
            )
            for item in progress
        ],
    )


def to_question_detail_response(scale: Scale, view: QuestionView) -> QuestionDetailResponse:
    return QuestionDetailResponse(
        id=view.id,
        text=view.text,
        scale=to_scale_response(scale),
        candidates=[
            CandidateState(
                item_id=candidate.item_id,
                source=candidate.source,
                title=candidate.title,
                state=candidate.state,
                golden_label=candidate.golden_label,
                judgements=[
                    JudgementEntry(
                        value=j.value,
                        rationale=j.rationale,
                        judged_by=j.judged_by,
                        judged_at=j.judged_at,
                    )
                    for j in candidate.judgements
                ],
            )
            for candidate in view.candidates
        ],
    )


def to_created_response(question_id: str, item_id: str, state: State) -> JudgementCreatedResponse:
    return JudgementCreatedResponse(question_id=question_id, item_id=item_id, state=state)
