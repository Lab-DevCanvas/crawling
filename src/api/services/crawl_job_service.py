"""
CrawlJobService — `/crawl-jobs` 수동 크롤링 트리거 API의 비즈니스 로직 계층.

역할/범위: 작업 생성(즉시 반환)과 실제 크롤링 실행(백그라운드)을 분리한다. `create_job()`은 라우터가
응답을 만들기 전에 호출되고, `execute_job()`은 `BackgroundTasks.add_task()`로 응답을 보낸 뒤
실행된다 — 오래 걸리는 크롤링이 HTTP 응답을 막지 않게 하기 위함이다.

실제 수집/적재는 `CrawlRunnerPort`(`src/core/ports/crawl_runner.py`) 구현체에 전부 위임한다 —
이 서비스는 MongoDB도, collector도 직접 알지 않는다(`docs/layer-responsibilities.md`).
인증은 아직 붙이지 않는다.
"""

from src.core.ports.crawl_job_repository import CrawlJobRepositoryPort
from src.core.ports.crawl_runner import CrawlRunnerPort
from src.shared.errors.crawl import UnknownSourceError
from src.shared.errors.crawl_job import CrawlJobAlreadyRunningError, CrawlJobNotFoundError
from src.shared.secret_scrub import scrub

ALL_SOURCES_TARGET = "all"


def _job_status(result: dict) -> str:
    """실행 결과를 작업 상태로 바꾼다. 소스 하나면 그 상태를, 전체면 소스들의 상태를 합쳐 본다."""
    if "results" not in result:
        return {"FAILED": "failed", "PARTIAL": "partial"}.get(
            result.get("status", "SUCCESS"), "completed"
        )
    if result.get("failures") or any(
        summary.get("status") == "PARTIAL" for summary in result["results"].values()
    ):
        return "partial"
    return "completed"


class CrawlJobService:
    def __init__(self, runner: CrawlRunnerPort, repository: CrawlJobRepositoryPort):
        self._runner = runner
        self._repository = repository

    def create_job(self, source: str | None) -> dict:
        """작업을 "pending" 상태로 즉시 생성해 반환한다(크롤링은 아직 실행하지 않음 — 라우터가 이
        반환값으로 응답을 만든 뒤 `execute_job()`을 백그라운드로 예약한다).

        `source`가 등록된 소스명도 "all"도 아니면 UnknownSourceError(중앙 핸들러가 422로 변환).
        같은 target(소스명 또는 "all")에 대해 이미 pending/running job이 있으면
        CrawlJobAlreadyRunningError(중앙 핸들러가 409로 변환) — 중복 크롤링으로 인한 자원 낭비를 막는다."""
        target = source or ALL_SOURCES_TARGET
        if target != ALL_SOURCES_TARGET and target not in self._runner.known_sources():
            raise UnknownSourceError(target)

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
        §2-2-1 참고)."""
        job = self._repository.find_by_id(job_id)
        if job is None:
            return

        self._repository.mark_running(job_id)
        target = job["source"]
        try:
            if target == ALL_SOURCES_TARGET:
                result = self._runner.run_all()
            else:
                result = self._runner.run_source(target)
        except Exception as e:  # noqa: BLE001 — 백그라운드 실행 실패를 작업 상태로 남기기 위한 의도적 흡수
            self._repository.mark_failed(job_id, scrub(str(e)))
            return

        status = _job_status(result)
        if status == "failed":
            self._repository.mark_failed(
                job_id, result.get("error") or "대상 항목을 하나도 받지 못했다"
            )
        elif status == "partial":
            self._repository.mark_partial(job_id, result)
        else:
            self._repository.mark_completed(job_id, result)
