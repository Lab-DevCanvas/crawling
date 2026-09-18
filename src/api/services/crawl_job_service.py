"""
CrawlJobService — `/crawl-jobs` 수동 크롤링 트리거 API의 비즈니스 로직 계층.

역할/범위: 작업 생성(즉시 반환) 및 실제 크롤링 실행(백그라운드)을 분리한다. `create_job()`은
라우터가 응답을 만들기 전에 호출되고, `execute_job()`은 `BackgroundTasks.add_task()`로 응답을
보낸 뒤 실행된다 — 오래 걸리는 크롤링이 HTTP 응답을 막지 않게 하기 위함(요구사항).

이 서비스는 `db: Database`를 직접 들고 있다는 점에서 다른 서비스(ActivityService 등)와 다르다 —
`src/core/services/crawl_runner.py`가 실행 시점에야 알 수 있는 소스별로 RawRepository/ActivityRepository를
동적으로 만들기 때문에, 이 서비스가 그 함수들에 db 핸들을 그대로 전달하는 얇은 오케스트레이션
역할만 한다(직접 pymongo 쿼리를 작성하지 않으므로 레이어 분리 원칙은 유지된다 —
docs/layer-responsibilities.md 참고). 인증은 이번 라운드에 붙이지 않는다(요구사항, 추후 별도 처리).
"""

from pymongo.database import Database

from src.api.errors import ConflictError, NotFoundError, UnprocessableEntityError
from src.core.ports.crawl_job_repository import CrawlJobRepositoryPort
from src.core.services.crawl_runner import build_collectors, run_all, run_source

ALL_SOURCES_TARGET = "all"


class CrawlJobNotFoundError(NotFoundError):
    def __init__(self, job_id: str):
        self.job_id = job_id
        super().__init__(f"crawl job not found: {job_id}")


class CrawlJobAlreadyRunningError(ConflictError):
    """같은 source에 대해 이미 pending/running인 job이 있을 때(중앙 핸들러가 409로 변환).

    upsert가 멱등적이라 동시 실행 자체가 데이터를 손상시키진 않지만, 같은 소스를 중복으로
    크롤링하는 자원 낭비를 막기 위해 생성 시점에 막는다."""

    def __init__(self, source: str, existing_job_id: str):
        self.source = source
        self.existing_job_id = existing_job_id
        # 중앙 핸들러 도입(AppError 리팩터) 이전에는 라우터가 이 메시지에 "완료 후 다시 시도하라"는
        # 실행 가능한 안내까지 붙였는데(git history: b38f9af 이전 commit 9069544의
        # `HTTPException(..., detail=f"이미 진행 중인 job이 있음(job_id={e.existing_job_id}) —
        # 완료 후 다시 시도하라")`), 예외 클래스 자체로 옮기는 과정에서 그 문장이 빠졌다 — 여기서
        # 복원한다(리뷰 지적사항, logs/error-handling-and-logging.md 참고).
        super().__init__(f"'{source}'에 이미 진행 중인 job이 있음(job_id={existing_job_id}) — 완료 후 다시 시도하라")


class UnknownCrawlSourceError(UnprocessableEntityError):
    """`create_job()`에 등록되지 않은 source명이 들어왔을 때(중앙 핸들러가 422로 변환).

    `src/core/services/crawl_runner.py`의 `UnknownSourceError`(같은 상황에서 `run_source()`가 던지는 예외)를
    그대로 상속하지 않는다 — `crawl_runner`는 `scripts/run_collectors.py`가 API 서버 없이 단독
    실행하는 공유 모듈이라 `src/api`(따라서 `AppError`)를 몰라야 한다(docs/layer-responsibilities.md
    "repository는 전부 src/infra/repositories/에 둔다" 절과 같은 판단 기준). 그래서 API 계층
    전용으로 이 클래스를 별도로 두고, `create_job()`이 여기서 직접 던진다(공통 계층의
    `UnknownSourceError`는 `run_source()`/`run_all()`이 실행 시점에 던지는 용도로 그대로 남는다 —
    `execute_job()`이 백그라운드에서 잡아 작업 상태에 기록하므로 HTTP 응답 변환이 필요 없다)."""

    def __init__(self, source: str):
        self.source = source
        super().__init__(f"unknown collector source: {source}")


class CrawlJobService:
    def __init__(self, db: Database, repository: CrawlJobRepositoryPort):
        self._db = db
        self._repository = repository

    def create_job(self, source: str | None) -> dict:
        """작업을 "pending" 상태로 즉시 생성해 반환한다(크롤링은 아직 실행하지 않음 — 라우터가 이
        반환값으로 응답을 만든 뒤 `execute_job()`을 백그라운드로 예약한다).

        `source`가 등록된 소스명도 "all"도 아니면 UnknownCrawlSourceError(중앙 핸들러가 422로 변환).
        같은 target(소스명 또는 "all")에 대해 이미 pending/running job이 있으면
        CrawlJobAlreadyRunningError(중앙 핸들러가 409로 변환) — 중복 크롤링으로 인한 자원 낭비를 막는다."""
        target = source or ALL_SOURCES_TARGET
        if target != ALL_SOURCES_TARGET and target not in build_collectors():
            raise UnknownCrawlSourceError(target)

        existing = self._repository.find_active_by_source(target)
        if existing is not None:
            raise CrawlJobAlreadyRunningError(target, str(existing["_id"]))

        job_id = self._repository.create(target)
        doc = self._repository.find_by_id(job_id)
        assert doc is not None  # 방금 생성한 문서라 반드시 존재함
        return doc

    def get_job(self, job_id: str) -> dict:
        doc = self._repository.find_by_id(job_id)
        if doc is None:
            raise CrawlJobNotFoundError(job_id)
        return doc

    def execute_job(self, job_id: str) -> None:
        """BackgroundTasks가 호출하는 실제 실행부. 백그라운드 태스크에서 발생한 예외는 호출자(HTTP
        클라이언트)에게 전달될 방법이 없으므로, 여기서는 예외를 삼키지 않는 다른 계층과 달리
        의도적으로 잡아 작업 문서에 "failed"/error로 기록한다(docs/error-handling-and-logging.md
        "크롤링 작업(crawl_jobs) 백그라운드 실행" 절 참고)."""
        job = self._repository.find_by_id(job_id)
        if job is None:
            return

        self._repository.mark_running(job_id)
        target = job["source"]
        try:
            if target == ALL_SOURCES_TARGET:
                result = run_all(self._db)
            else:
                result = run_source(self._db, target)
        except Exception as e:  # noqa: BLE001 — 백그라운드 실행 실패를 작업 상태로 남기기 위한 의도적 흡수
            self._repository.mark_failed(job_id, str(e))
            return

        self._repository.mark_completed(job_id, result)
