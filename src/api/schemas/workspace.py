"""개인 작업공간 HTTP 계약. 채팅·메시지 고정 상태와 저장 한도를 검증한다."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

Identifier = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")]


class SavedMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Identifier
    isPinned: bool = False
    role: Literal["user", "assistant"]
    text: str = Field(max_length=20000)
    createdAt: str = Field(max_length=40)
    resultIds: list[Identifier] = Field(default_factory=list, max_length=10)
    comparisonTargetIds: list[Identifier] = Field(default_factory=list, max_length=10)
    aiResult: dict[str, JsonValue] | None = None
    error: bool = False
    requestId: Identifier | None = None
    errorCode: str | None = Field(default=None, max_length=100)
    retryable: bool | None = None


class SavedConversation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Identifier
    isPinned: bool = False
    title: str = Field(max_length=200)
    messages: list[SavedMessage] = Field(default_factory=list, max_length=200)
    updatedAt: str = Field(max_length=40)

    @model_validator(mode="after")
    def unique_message_ids(self) -> Self:
        if len({message.id for message in self.messages}) != len(self.messages):
            raise ValueError("메시지 식별자는 대화 안에서 중복될 수 없습니다.")
        return self


class WorkspaceData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    savedIds: list[Identifier] = Field(default_factory=list, max_length=1000)
    applyPlanIds: list[Identifier] = Field(default_factory=list, max_length=1000)
    conversations: list[SavedConversation] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def bounded_size(self) -> Self:
        if len(self.model_dump_json().encode("utf-8")) > 2_000_000:
            raise ValueError("개인 작업공간은 2MB 이하로 저장해주세요.")
        if sum(conversation.isPinned for conversation in self.conversations) > 5:
            raise ValueError("채팅방은 최대 5개까지 고정할 수 있습니다.")
        if len({c.id for c in self.conversations}) != len(self.conversations):
            raise ValueError("대화 식별자는 중복될 수 없습니다.")
        return self


class WorkspaceRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    data: WorkspaceData


class WorkspaceUpdate(WorkspaceRead):
    """읽었던 revision과 새 데이터 전체를 전달한다."""


class FitAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Identifier
    action: Literal["view", "apply", "dismiss", "reset"]


class FitSignal(FitAction):
    at: int


class FitHistory(BaseModel):
    rows: list[FitSignal]
    savedAt: dict[str, int]
    plannedAt: dict[str, int]


ScoreBand = Literal["0", "10", "20", "30", "40", "50", "60", "70", "80", "90"]


class FitCounts(BaseModel):
    variant: Literal["A", "B"] | None = None
    band: ScoreBand | None = None
    model_config = ConfigDict(extra="forbid")
    viewed: int = Field(ge=0, le=100, strict=True)
    clicked: int = Field(ge=0, le=100, strict=True)
    saved: int = Field(ge=0, le=100, strict=True)


class BandCounts(BaseModel):
    viewed: int
    clicked: int
    saved: int


class DailyFit(BandCounts):
    day: str
    variants: dict[Literal["A", "B"], BandCounts] = Field(default_factory=dict)
    bands: dict[ScoreBand, BandCounts] = Field(default_factory=dict)


class VectorSource(BaseModel):
    source: str
    indexed: int
    pending: int
    dead: int
    missing: int


class VectorCoverage(BaseModel):
    checked_at: str
    used: int
    limit: int
    sources: list[VectorSource]


class FitStats(BaseModel):
    coverage: VectorCoverage | None = None
    days: list[DailyFit]
