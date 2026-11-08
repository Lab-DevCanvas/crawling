"""
판정 화면(`/judge`) 요청·응답 스키마.

역할/범위: 화면이 쓰는 API의 계약만 정의한다. 값의 허용 범위(척도)는 여기에 적지 않는다 — 선언
(`pipelines/judgement_scales.toml`)이 소유하므로 `value`는 문자열로만 받고 서비스가 선언과 대조한다.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class JudgementCreateRequest(BaseModel):
    """판정 하나를 덧붙이는 요청."""

    model_config = ConfigDict(extra="forbid")

    question_id: str = Field(min_length=1, max_length=200)
    item_id: str = Field(min_length=1, max_length=500)
    value: str = Field(min_length=1, max_length=50, description="활성 척도가 허용하는 값 중 하나.")
    rationale: str = Field(max_length=5000, description="왜 그렇게 판정했는가. 비면 거절한다.")
    judged_by: str = Field(
        max_length=100, description="판정자 이름. 인증이 없으므로 자기 신고이고 검증되지 않는다."
    )


class ScaleResponse(BaseModel):
    name: str
    values: list[str] = Field(description="화면이 버튼을 그리는 순서.")
    positive: list[str]
    description: str


class JudgementEntry(BaseModel):
    """이미 남은 판정 하나."""

    value: str
    rationale: str
    judged_by: str
    judged_at: datetime


class QuestionSummary(BaseModel):
    id: str
    text: str
    candidates: int
    settled: int
    conflicted: int
    unmarked: int


class QuestionListResponse(BaseModel):
    scale: ScaleResponse
    questions: list[QuestionSummary]


class CandidateState(BaseModel):
    item_id: str
    source: str
    title: str
    state: str = Field(description="`unmarked`, `settled`, `conflicted` 중 하나.")
    golden_label: str | None = Field(
        default=None, description="정답집 파일에 이미 적힌 표시. 없으면 null."
    )
    judgements: list[JudgementEntry] = Field(description="이 항목의 모든 판정, 시간순.")


class QuestionDetailResponse(BaseModel):
    id: str
    text: str
    scale: ScaleResponse
    candidates: list[CandidateState]


class JudgementCreatedResponse(BaseModel):
    question_id: str
    item_id: str
    state: str = Field(description="이 판정을 담은 뒤 그 항목의 상태.")
