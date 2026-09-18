"""
원본 수집 항목(`raw_*` 컬렉션) 도메인 예외 — `RawService`(`src/api/services/raw_service.py`)가 던진다.
"""

from src.shared.errors.base import NotFoundError


class RawItemNotFoundError(NotFoundError):
    """해당 `native_id`의 원본 항목이 없을 때."""

    def __init__(self, native_id: str):
        self.native_id = native_id
        super().__init__(f"raw item not found: {native_id}")


class RawItemVersionNotFoundError(NotFoundError):
    """`native_id` 자체는 존재하지만, 요청한 `version`이 그 항목의 버전 이력에 없을 때(예: 롤백
    대상 버전 번호를 잘못 지정). "항목 자체가 없음"(`RawItemNotFoundError`)과 메시지로 구분한다."""

    def __init__(self, native_id: str, version: int):
        self.native_id = native_id
        self.version = version
        super().__init__(
            f"raw item version not found: {native_id} v{version}",
            details={"native_id": native_id, "version": version},
        )
