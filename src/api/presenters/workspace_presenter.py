"""개인 작업공간 도메인 결과를 HTTP 모델로 변환한다."""

from src.api.schemas.workspace import FitHistory, FitStats, WorkspaceRead


def to_workspace_read(value: dict) -> WorkspaceRead:
    return WorkspaceRead.model_validate(value)


def to_fit_history(value: dict) -> FitHistory:
    return FitHistory.model_validate(value)


def to_fit_stats(days: list[dict], coverage: dict | None = None) -> FitStats:
    return FitStats.model_validate({"days": days, "coverage": coverage})
