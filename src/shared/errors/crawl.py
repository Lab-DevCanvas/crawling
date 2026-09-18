"""
collector 실행 도메인 예외 — `src/core/services/collection/crawl_runner.py`가 실행 시점에 던지고,
`CrawlJobService.create_job()`(`src/api/services/crawl_job_service.py`)이 작업 생성 시점의 사전
검증에서도 같은 예외를 던진다.

두 호출부가 같은 예외를 공유할 수 있는 이유: 이 파일은 `fastapi`를 import하지 않으므로, API 서버
없이 단독 실행되는 `scripts/run_collectors.py` 경로에서도 그대로 쓸 수 있다.
"""

from src.shared.errors.base import ConflictError, UnprocessableEntityError


class UnknownSourceError(UnprocessableEntityError):
    """등록된 collector가 없는 source명이 요청됐을 때(오타 등). 값의 형식은 맞지만 가리키는 대상이
    없는 경우라 422다."""

    def __init__(self, source: str):
        self.source = source
        super().__init__(f"unknown collector source: {source}")


class SourceDisabledError(ConflictError):
    """운영자가 소스 설정에서 `enabled=False`로 명시적으로 비활성화한 소스가 요청됐을 때. 소스 설정
    레코드 자체가 없는 소스는 이 예외 대상이 아니다(`SourceConfigRepository.is_enabled()` 참고).
    요청 값 자체는 유효하고 현재 운영 상태와만 충돌하므로 409다."""

    def __init__(self, source: str):
        self.source = source
        super().__init__(f"source is disabled by operator: {source}")
