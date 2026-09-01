"""
`/crawl-jobs` 라우터 — 수동 크롤링 트리거 API(특정 소스 하나 또는 전체 소스).

역할/범위: HTTP 계약만 정의한다. POST는 작업을 "pending"으로 즉시 생성하고 작업 id를 반환한 뒤,
실제 크롤링(`CrawlJobService.execute_job()`)은 `BackgroundTasks`로 응답 전송 이후 실행한다 —
크롤링이 오래 걸려도 이 엔드포인트 자체는 즉시 응답한다(요구사항). 진행 상태/결과는 별도로
GET `/crawl-jobs/{job_id}`에서 조회한다. 작업 이력은 MongoDB(`crawl_jobs` 컬렉션)에 남으므로 서버가
재시작돼도 유지된다.

인증은 이번 라운드에 붙이지 않는다(요구사항 명시, 추후 별도 처리 예정) — 데모/내부용 엔드포인트다.
"""

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status

from src.api.deps import get_crawl_job_service
from src.api.schemas.crawl_job import CrawlJobCreate, CrawlJobRead
from src.api.schemas.errors import ErrorDetail
from src.api.services.crawl_job_service import (
    CrawlJobAlreadyRunningError,
    CrawlJobNotFoundError,
    CrawlJobService,
)
from src.common.crawl_runner import UnknownSourceError

router = APIRouter(prefix="/crawl-jobs", tags=["crawl-jobs"])


def _to_read_model(doc: dict) -> CrawlJobRead:
    return CrawlJobRead(id=str(doc["_id"]), **{k: v for k, v in doc.items() if k != "_id"})


# 이 엔드포인트의 422는 두 가지 다른 바디 형태를 가질 수 있다:
#   (1) payload.source가 SOURCE_REGISTRY에 없는 값 -> ErrorDetail({"detail": "문자열"})
#   (2) payload 자체가 CrawlJobCreate 스키마와 안 맞음 -> FastAPI 자동 검증이 던지는
#       HTTPValidationError({"detail": [{"loc": ..., "msg": ..., "type": ...}, ...]})
# responses=에 (1)만 적으면 openapi.json에서 (2)가 사라져(FastAPI가 같은 상태코드를 덮어씀) SDK가
# "detail은 항상 문자열"로 잘못 문서화된다 — anyOf로 두 형태를 모두 명시해야 한다.
_TRIGGER_CRAWL_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_422_UNPROCESSABLE_CONTENT: {
        "description": (
            "요청 검증 실패 — 두 경우 중 하나. (1) source가 알 수 없는 collector source면 "
            "ErrorDetail(detail이 문자열). (2) payload 자체가 CrawlJobCreate 스키마에 안 맞으면 "
            "FastAPI 자동 검증이 던지는 HTTPValidationError(detail이 객체 배열)."
        ),
        "content": {
            "application/json": {
                "schema": {
                    "anyOf": [
                        {"$ref": "#/components/schemas/ErrorDetail"},
                        {"$ref": "#/components/schemas/HTTPValidationError"},
                    ]
                }
            }
        },
    },
    status.HTTP_409_CONFLICT: {
        "model": ErrorDetail,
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


_GET_CRAWL_JOB_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_404_NOT_FOUND: {
        "model": ErrorDetail,
        "description": "job_id에 해당하는 crawl job이 crawl_jobs 컬렉션에 없음",
    }
}


@router.get(
    "/{job_id}",
    response_model=CrawlJobRead,
    responses=_GET_CRAWL_JOB_RESPONSES,
)
def get_crawl_job(job_id: str, service: CrawlJobService = Depends(get_crawl_job_service)) -> CrawlJobRead:
    try:
        job = service.get_job(job_id)
    except CrawlJobNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="crawl job not found")
    return _to_read_model(job)
