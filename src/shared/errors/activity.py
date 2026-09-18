"""
통합 활동(`common_activities`) 도메인 예외 — `ActivityService`(`src/api/services/activity_service.py`)가
던진다.
"""

from src.shared.errors.base import ConflictError, NotFoundError, ValidationError


class ActivityNotFoundError(NotFoundError):
    """해당 id의 활동 문서가 없을 때."""

    def __init__(self, activity_id: str):
        self.activity_id = activity_id
        super().__init__(f"activity not found: {activity_id}")


class ActivityNotMergedError(ConflictError):
    """병합돼 있지 않은(또는 애초에 존재하지 않는) 문서를 원복하려 할 때. 요청 자체는 유효하지만
    "원복할 대상이 없다"는 현재 상태와의 충돌이므로 404가 아니라 409다."""

    def __init__(self, activity_id: str):
        self.activity_id = activity_id
        super().__init__(f"activity is not merged, nothing to unmerge: {activity_id}")


class InvalidPublishStatusError(ValidationError):
    """관리자가 지정한 `publish_status`가 허용된 값(PUBLISHED/REVIEW_REQUIRED/HIDDEN) 밖일 때."""

    def __init__(self, publish_status: str):
        self.publish_status = publish_status
        super().__init__(f"invalid publish_status: {publish_status!r}")


class InvalidCursorError(ValidationError):
    """커서 기반 목록 조회의 `cursor` 값이 유효한 문서 id 문자열이 아닐 때(예: 클라이언트가 손으로
    조작한 값). 리포지토리가 `ValueError`로 알리면 서비스가 이 예외로 감싼다."""

    def __init__(self, cursor: str):
        self.cursor = cursor
        super().__init__(f"invalid cursor: {cursor!r}")
