"""표의 행을 화면이 쓰는 모양으로 바꾼다.

**읽기 전용 값을 함께 내보낸다**(분모 수, 라벨 수). 고칠 수 없는 값을 보여 주는 이유: 그 수가
왜 이 질문의 지표 표본이 적은지를 말한다 — 필수 근거가 0이면 그 질문은 포함률 지표에서 빠지고,
그 사실이 보이지 않으면 사람이 표본 수를 품질로 읽는다.
"""

from __future__ import annotations

from collections.abc import Sequence

from src.api.schemas.workbench import (
    GridImportResponse,
    LabelGridResponse,
    LabelGridRow,
    QuestionGridResponse,
    QuestionGridRow,
)
from src.core.services.evaluation.golden_grid import LabelRowView, QuestionRowView


def to_question_row(row: QuestionRowView) -> QuestionGridRow:
    return QuestionGridRow(
        question_id=row.question_id,
        text=row.text,
        intent=row.intent,
        profile_id=row.profile_id,
        answerability=row.answerability,
        gating=row.gating,
        expects_empty=row.expects_empty,
        origin=row.origin,
        verified_by=row.verified_by,
        required_evidence=row.required_evidence,
        required_facts=row.required_facts,
        labels=row.labels,
        labels_verified=row.labels_verified,
    )


def to_label_row(row: LabelRowView) -> LabelGridRow:
    return LabelGridRow(
        question_id=row.question_id,
        item_id=row.item_id,
        purpose_match=row.purpose_match,
        eligibility=row.eligibility,
        reason=row.reason,
        quotes=list(row.quotes),
        missing_in_source=list(row.missing_in_source),
        missing_in_profile=list(row.missing_in_profile),
        origin=row.origin,
        verified_by=row.verified_by,
    )


def to_question_grid(rows: Sequence[QuestionRowView]) -> QuestionGridResponse:
    return QuestionGridResponse(rows=[to_question_row(row) for row in rows])


def to_label_grid(rows: Sequence[LabelRowView]) -> LabelGridResponse:
    return LabelGridResponse(rows=[to_label_row(row) for row in rows])


def to_grid_import(
    applied: int,
    *,
    scope: str,
    triggered_dag: str = "",
    triggered_run: str = "",
    trigger_problem: str = "",
) -> GridImportResponse:
    """되읽은 결과. 반영한 행 수를 그대로 돌려준다 — 사람이 "몇 행이 들어갔나"로 확인한다.

    이어서 깨운 회차와 그 실패를 **따로** 싣는다. 합치면 깨우지 못한 것이 되읽기 실패로 읽혀
    사람이 같은 파일을 다시 올리고, 그 되읽기가 행마다 저장소에 다시 쓴다.
    """
    return GridImportResponse(
        applied=applied,
        scope=scope,
        triggered_dag=triggered_dag,
        triggered_run=triggered_run,
        trigger_problem=trigger_problem,
    )
