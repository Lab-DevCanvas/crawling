"""AI 추천·비교·계획 HTTP 계약과 입력 한도. 도메인 계약은 core 타입을 재사용한다."""

from dataclasses import asdict
from datetime import date
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from src.core.types.ai_search import (
    Comparison,
    Evidence,
    GroundedClaim,
    Mode,
    PlanStep,
    SearchCard,
    SearchFilters,
    SearchHistory,
    SearchProfile,
)


class AISearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=2000)
    history: list[SearchHistory] = Field(default_factory=list, max_length=6)
    previous_result_ids: list[str] = Field(default_factory=list, max_length=10)
    profile: SearchProfile | None = None
    filters: SearchFilters = Field(default_factory=SearchFilters)
    limit: int = Field(default=10, ge=1, le=10)
    conversation_id: str | None = Field(default=None, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    message_id: str | None = Field(default=None, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")

    @field_validator("message")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("질문을 입력해주세요.")
        return value.strip()

    @model_validator(mode="after")
    def bounded_context(self) -> Self:
        if sum(len(m.text) for m in self.history) > 12000:
            raise ValueError("대화 이력은 총 12000자 이하입니다.")
        if any(not m.text.strip() or len(m.text) > 4000 for m in self.history):
            raise ValueError("대화 메시지는 1~4000자입니다.")
        if any(
            len(i) != 24 or any(c not in "0123456789abcdefABCDEF" for c in i)
            for i in self.previous_result_ids
        ):
            raise ValueError("공고 상세 ID 형식이 올바르지 않습니다.")
        for value in (self.filters.deadline_after, self.filters.deadline_before):
            if value:
                date.fromisoformat(value)
        if self.profile:
            if self.profile.age is not None and not 0 <= self.profile.age <= 120:
                raise ValueError("나이 범위를 확인해주세요.")
            if self.profile.income is not None and not 0 <= self.profile.income <= 10000:
                raise ValueError("소득 비율 범위를 확인해주세요.")
            if any(isinstance(v, str) and len(v) > 100 for v in asdict(self.profile).values()):
                raise ValueError("프로필 값이 너무 깁니다.")
        if any(isinstance(v, str) and len(v) > 100 for v in asdict(self.filters).values()):
            raise ValueError("필터 값이 너무 깁니다.")
        return self


class AISearchResponse(BaseModel):
    request_id: str
    as_of: str
    status: Literal["ok", "needs_clarification", "no_results", "degraded"]
    answer: str
    mode: Mode
    interpreted_filters: SearchFilters
    results: list[SearchCard]
    claims: list[GroundedClaim]
    citations: list[Evidence]
    comparisons: list[Comparison]
    plan: list[PlanStep]
    retrieval_mode: Literal["keyword", "hybrid", "hybrid_rerank"]
    warnings: list[str]
    clarifying_question: str | None


class AISearchProgress(BaseModel):
    stage: Literal["interpreting", "searching", "filtering", "generating", "verifying"]
    request_id: str | None = None


class AISearchStreamError(BaseModel):
    code: str
    detail: str
    status: int
    request_id: str | None = None
