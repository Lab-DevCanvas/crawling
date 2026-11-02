"""개인 작업공간 HTTP 계약. 메시지 수·문자 수·전체 크기를 제한한다."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

Identifier = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")]


class SavedMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Identifier
    role: Literal["user", "assistant"]
    text: str = Field(max_length=20000)
    createdAt: str = Field(max_length=40)
    resultIds: list[Identifier] = Field(default_factory=list, max_length=10)
    comparisonTargetIds: list[Identifier] = Field(default_factory=list, max_length=10)
    aiResult: dict[str, JsonValue] | None = None
    error: bool = False
    errorCode: str | None = Field(default=None, max_length=100)
    retryable: bool | None = None


class SavedConversation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Identifier
    title: str = Field(max_length=200)
    messages: list[SavedMessage] = Field(default_factory=list, max_length=200)
    updatedAt: str = Field(max_length=40)


class WorkspaceData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    savedIds: list[Identifier] = Field(default_factory=list, max_length=1000)
    applyPlanIds: list[Identifier] = Field(default_factory=list, max_length=1000)
    conversations: list[SavedConversation] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def bounded_size(self) -> Self:
        if len(self.model_dump_json().encode("utf-8")) > 2_000_000:
            raise ValueError("개인 작업공간은 2MB 이하로 저장해주세요.")
        if len({c.id for c in self.conversations}) != len(self.conversations):
            raise ValueError("대화 식별자는 중복될 수 없습니다.")
        return self


class WorkspaceRead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    data: WorkspaceData


class WorkspaceUpdate(WorkspaceRead):
    """읽었던 revision과 새 데이터 전체를 전달한다."""
