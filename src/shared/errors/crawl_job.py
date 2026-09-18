"""
수동 크롤링 작업(`crawl_jobs` 컬렉션) 도메인 예외 — `CrawlJobService`
(`src/api/services/crawl_job_service.py`)가 던진다.

"요청한 source가 등록된 collector가 아니다"는 작업 관리가 아니라 collector 실행의 문제라
`src/shared/errors/crawl.py`의 `UnknownSourceError`를 그대로 쓴다 — 같은 상황에 예외가 둘이면
어느 쪽을 잡아야 하는지가 호출부마다 달라진다.
"""

from src.shared.errors.base import ConflictError, NotFoundError


class CrawlJobNotFoundError(NotFoundError):
    """해당 id의 크롤링 작업 문서가 없을 때."""

    def __init__(self, job_id: str):
        self.job_id = job_id
        super().__init__(f"crawl job not found: {job_id}")


class CrawlJobAlreadyRunningError(ConflictError):
    """같은 source에 대해 이미 pending/running인 작업이 있을 때.

    적재가 멱등적이라 동시 실행 자체가 데이터를 손상시키진 않지만, 같은 소스를 중복으로 크롤링하는
    자원 낭비를 막기 위해 생성 시점에 막는다."""

    def __init__(self, source: str, existing_job_id: str):
        self.source = source
        self.existing_job_id = existing_job_id
        super().__init__(
            f"'{source}'에 이미 진행 중인 job이 있음(job_id={existing_job_id}) — 완료 후 다시 시도하라"
        )
