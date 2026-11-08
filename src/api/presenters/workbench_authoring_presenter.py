"""작업대의 질문·후보·판정 응답 조립.

역할/범위: 서비스가 만든 값을 응답 모델로 옮기는 순수 함수만 둔다. 라우터가 모델을 직접 만들지
않는 이유는 `scripts/checks/router_rules.py`가 막는 것이기도 하고, 응답 모양이 바뀔 때 고칠
자리가 한 곳이어야 하기 때문이다.
"""

from collections.abc import Sequence

from src.api.schemas.workbench_authoring import (
    CandidateJudgementResponse,
    CandidateResponse,
    OverviewResponse,
    ProposalResponse,
    QuestionCreatedResponse,
    QuestionDetailResponse,
    QuestionListResponse,
    QuestionRowResponse,
)
from src.core.services.evaluation.desk_views import Overview, QuestionRow, QuestionView
from src.core.types.golden import Question
from src.shared.config.judgement_scales import Scale


def to_question_list_response(rows: Sequence[QuestionRow]) -> QuestionListResponse:
    return QuestionListResponse(
        questions=[QuestionRowResponse(**vars(row)) for row in rows],
    )


def to_overview_response(overview: Overview) -> OverviewResponse:
    return OverviewResponse(**vars(overview))


def to_question_created_response(question: Question) -> QuestionCreatedResponse:
    return QuestionCreatedResponse(question_id=question.question_id, status=question.status)


def to_question_detail_response(view: QuestionView, scale: Scale) -> QuestionDetailResponse:
    """질문 하나와 후보들. 값 버튼은 **선언에서** 온다 — 화면이 값을 하드코딩하지 않게."""
    return QuestionDetailResponse(
        question_id=view.id,
        text=view.text,
        scale_values=list(scale.values),
        positive_values=list(scale.positive),
        candidates=[
            CandidateResponse(
                item_id=candidate.item_id,
                source=candidate.source,
                title=candidate.title,
                state=candidate.state,
                judgements=[
                    CandidateJudgementResponse(
                        value=judgement.value,
                        rationale=judgement.rationale,
                        judged_by=judgement.judged_by,
                    )
                    for judgement in candidate.judgements
                ],
            )
            for candidate in view.candidates
        ],
    )


def to_proposal_response(added: int) -> ProposalResponse:
    return ProposalResponse(added=added)
