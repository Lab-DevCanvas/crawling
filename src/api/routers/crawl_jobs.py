"""
`/crawl-jobs` 라우터 — 수동 크롤링 트리거 API(특정 소스 하나 또는 전체 소스).

역할/범위: HTTP 계약만 정의한다. POST는 작업을 "pending"으로 즉시 생성하고 작업 id를 반환한 뒤,
실제 크롤링(`CrawlJobService.execute_job()`)은 `BackgroundTasks`로 응답 전송 이후 실행한다 —
크롤링이 오래 걸려도 이 엔드포인트 자체는 즉시 응답한다. 진행 상태/결과는 별도로
GET `/crawl-jobs/{job_id}`에서 조회한다. 작업 이력은 MongoDB(`crawl_jobs` 컬렉션)에 남으므로 서버가
재시작돼도 유지된다. 응답 모델 조립은 `src/api/presenters/crawl_job_presenter.py`, `responses=`
에러 응답 문서화 상수는 `src/api/responses/crawl_jobs.py`에 있다(docs/layer-responsibilities.md).

인증은 아직 붙지 않았다 — 데모/내부용 엔드포인트다.

`CrawlJobService.create_job()`이 던지는 `UnknownSourceError`(422)/`CrawlJobAlreadyRunningError`
(409), `get_job()`이 던지는 `CrawlJobNotFoundError`(404)는 모두 `AppError` 서브클래스라 여기서
`try/except`로 잡지 않는다 — 중앙 핸들러(src/api/errors/handlers.py)가 자동으로 Problem Details 응답으로
변환한다.
"""

from fastapi import APIRouter, BackgroundTasks, Depends, status

from src.api.deps import get_crawl_job_service
from src.api.presenters.crawl_job_presenter import to_crawl_job_read
from src.api.responses.crawl_jobs import (
    ALREADY_RUNNING_RESPONSE,
    NOT_FOUND_RESPONSE,
    UNPROCESSABLE_SOURCE_RESPONSE,
)
from src.api.schemas.crawl_job import CrawlJobCreate, CrawlJobRead
from src.api.services.crawl_job_service import CrawlJobService

router = APIRouter(prefix="/crawl-jobs", tags=["crawl-jobs"])


@router.post(
    "",
    response_model=CrawlJobRead,
    status_code=status.HTTP_202_ACCEPTED,
    responses={**UNPROCESSABLE_SOURCE_RESPONSE, **ALREADY_RUNNING_RESPONSE},
)
def trigger_crawl(
    payload: CrawlJobCreate,
    background_tasks: BackgroundTasks,
    service: CrawlJobService = Depends(get_crawl_job_service),
) -> CrawlJobRead:
    job = service.create_job(payload.source)
    background_tasks.add_task(service.execute_job, str(job["_id"]))
    return to_crawl_job_read(job)


@router.get(
    "/{job_id}",
    response_model=CrawlJobRead,
    responses=NOT_FOUND_RESPONSE,
)
def get_crawl_job(
    job_id: str, service: CrawlJobService = Depends(get_crawl_job_service)
) -> CrawlJobRead:
    job = service.get_job(job_id)
    return to_crawl_job_read(job)
