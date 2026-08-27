"""
`/crawl-jobs` 라우터 — 수동 크롤링 트리거 API(특정 소스 하나 또는 전체 소스).

역할/범위: HTTP 계약만 정의한다. POST는 작업을 "pending"으로 즉시 생성하고 작업 id를 반환한 뒤,
실제 크롤링(`CrawlJobService.execute_job()`)은 `BackgroundTasks`로 응답 전송 이후 실행한다 —
크롤링이 오래 걸려도 이 엔드포인트 자체는 즉시 응답한다(요구사항). 진행 상태/결과는 별도로
GET `/crawl-jobs/{job_id}`에서 조회한다. 작업 이력은 MongoDB(`crawl_jobs` 컬렉션)에 남으므로 서버가
재시작돼도 유지된다.

인증은 이번 라운드에 붙이지 않는다(요구사항 명시, 추후 별도 처리 예정) — 데모/내부용 엔드포인트다.
"""

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status

from src.api.deps import get_crawl_job_service
from src.api.schemas.crawl_job import CrawlJobCreate, CrawlJobRead
from src.api.services.crawl_job_service import (
    CrawlJobAlreadyRunningError,
    CrawlJobNotFoundError,
    CrawlJobService,
)
from src.common.crawl_runner import UnknownSourceError

router = APIRouter(prefix="/crawl-jobs", tags=["crawl-jobs"])


def _to_read_model(doc: dict) -> CrawlJobRead:
    return CrawlJobRead(id=str(doc["_id"]), **{k: v for k, v in doc.items() if k != "_id"})


@router.post("", response_model=CrawlJobRead, status_code=status.HTTP_202_ACCEPTED)
def trigger_crawl(
    payload: CrawlJobCreate,
    background_tasks: BackgroundTasks,
    service: CrawlJobService = Depends(get_crawl_job_service),
) -> CrawlJobRead:
    try:
        job = service.create_job(payload.source)
    except UnknownSourceError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"unknown collector source: {payload.source}",
        )
    except CrawlJobAlreadyRunningError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"이미 진행 중인 job이 있음(job_id={e.existing_job_id}) — 완료 후 다시 시도하라",
        )

    background_tasks.add_task(service.execute_job, str(job["_id"]))
    return _to_read_model(job)


@router.get("/{job_id}", response_model=CrawlJobRead)
def get_crawl_job(job_id: str, service: CrawlJobService = Depends(get_crawl_job_service)) -> CrawlJobRead:
    try:
        job = service.get_job(job_id)
    except CrawlJobNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="crawl job not found")
    return _to_read_model(job)
