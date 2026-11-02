"""개인 작업공간 도메인 결과를 HTTP 모델로 변환한다."""

from src.api.schemas.workspace import WorkspaceRead


def to_workspace_read(value: dict) -> WorkspaceRead:
    return WorkspaceRead.model_validate(value)
