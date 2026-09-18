"""
`/crawl-jobs` 라우터 — 수동 크롤링 트리거 API(특정 소스 하나 또는 전체 소스).

역할/범위: HTTP 계약만 정의한다. POST는 작업을 "pending"으로 즉시 생성하고 작업 id를 반환한 뒤,
실제 크롤링(`CrawlJobService.execute_job()`)은 `BackgroundTasks`로 응답 전송 이후 실행한다 —
크롤링이 오래 걸려도 이 엔드포인트 자체는 즉시 응답한다(요구사항). 진행 상태/결과는 별도로
GET `/crawl-jobs/{job_id}`에서 조회한다. 작업 이력은 MongoDB(`crawl_jobs` 컬렉션)에 남으므로 서버가
재시작돼도 유지된다.

인증은 이번 라운드에 붙이지 않는다(요구사항 명시, 추후 별도 처리 예정) — 데모/내부용 엔드포인트다.

`CrawlJobService.create_job()`이 던지는 `UnknownCrawlSourceError`(422)/`CrawlJobAlreadyRunningError`
(409), `get_job()`이 던지는 `CrawlJobNotFoundError`(404)는 모두 `AppError` 서브클래스라 여기서
`try/except`로 잡지 않는다 — 중앙 핸들러(src/api/errors.py)가 자동으로 Problem Details 응답으로
변환한다.
"""

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, status

from src.api.deps import get_crawl_job_service
from src.api.schemas.crawl_job import CrawlJobCreate, CrawlJobRead
from src.api.schemas.errors import ProblemDetail
from src.api.services.crawl_job_service import CrawlJobService

router = APIRouter(prefix="/crawl-jobs", tags=["crawl-jobs"])


def _to_read_model(doc: dict) -> CrawlJobRead:
    return CrawlJobRead(id=str(doc["_id"]), **{k: v for k, v in doc.items() if k != "_id"})


# 이 엔드포인트의 422는 두 가지 다른 원인으로 발생할 수 있지만, 둘 다 이제 같은 ProblemDetail
# 바디 모양이다:
#   (1) payload.source가 SOURCE_REGISTRY에 없는 값 -> UnknownCrawlSourceError(AppError 서브클래스,
#       app_error_handler가 변환)
#   (2) payload 자체가 CrawlJobCreate 스키마와 안 맞음(예: source가 문자열이 아님) -> FastAPI가
#       던지는 RequestValidationError, validation_error_handler(src/api/errors.py)가 변환
# (2026-09-18 이전에는 (2)가 FastAPI 기본 HTTPValidationError({"detail": [...]}) 모양을 그대로 내려줘
# (1)과 바디 모양이 달랐다 — validation_error_handler 도입으로 통일됐다, logs/error-handling-and-logging.md 참고).
_TRIGGER_CRAWL_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_422_UNPROCESSABLE_CONTENT: {
        "model": ProblemDetail,
        "description": (
            "요청 검증 실패 — 두 경우 중 하나. (1) source가 알 수 없는 collector source, "
            "(2) payload 자체가 CrawlJobCreate 스키마에 안 맞음. 둘 다 ProblemDetail(Problem "
            "Details) 바디로 응답한다 — (2)는 FastAPI 자체 검증 에러 목록을 details.errors에 담는다."
        ),
    },
    status.HTTP_409_CONFLICT: {
        "model": ProblemDetail,
        "description": "같은 source에 대해 이미 진행 중인(pending/running) crawl job이 존재함 — 완료 후 재시도",
    },
}


@router.post(
    "",
    response_model=CrawlJobRead,
    status_code=status.HTTP_202_ACCEPTED,
    responses=_TRIGGER_CRAWL_RESPONSES,
)
def trigger_crawl(
    payload: CrawlJobCreate,
    background_tasks: BackgroundTasks,
    service: CrawlJobService = Depends(get_crawl_job_service),
) -> CrawlJobRead:
    job = service.create_job(payload.source)
    background_tasks.add_task(service.execute_job, str(job["_id"]))
    return _to_read_model(job)


_GET_CRAWL_JOB_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_404_NOT_FOUND: {
        "model": ProblemDetail,
        "description": "job_id에 해당하는 crawl job이 crawl_jobs 컬렉션에 없음",
    }
}


@router.get(
    "/{job_id}",
    response_model=CrawlJobRead,
    responses=_GET_CRAWL_JOB_RESPONSES,
)
def get_crawl_job(job_id: str, service: CrawlJobService = Depends(get_crawl_job_service)) -> CrawlJobRead:
    job = service.get_job(job_id)
    return _to_read_model(job)
