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

from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status

from src.api.deps import get_collection_failure_service, get_crawl_job_service
from src.api.presenters.crawl_job_presenter import to_collection_failure_list, to_crawl_job_read
from src.api.responses.crawl_jobs import (
    ALREADY_RUNNING_RESPONSE,
    NOT_FOUND_RESPONSE,
    UNPROCESSABLE_SOURCE_RESPONSE,
)
from src.api.schemas.crawl_job import CollectionFailureListResponse, CrawlJobCreate, CrawlJobRead
from src.api.services.collection_failure_service import CollectionFailureService
from src.api.services.crawl_job_service import CrawlJobService

router = APIRouter(prefix="/crawl-jobs", tags=["crawl-jobs"])


@router.post(
    "",
    response_model=CrawlJobRead,
    status_code=status.HTTP_202_ACCEPTED,
    responses={**UNPROCESSABLE_SOURCE_RESPONSE, **ALREADY_RUNNING_RESPONSE},
    # 오케스트레이터가 같은 일을 하고, **이 경로는 그보다 위험하다** — 아래 함수 설명 참고.
    deprecated=True,
)
def trigger_crawl(
    payload: CrawlJobCreate,
    background_tasks: BackgroundTasks,
    service: CrawlJobService = Depends(get_crawl_job_service),
) -> CrawlJobRead:
    """수동 수집 트리거. **쓰지 않는다 — 오케스트레이터가 같은 일을 한다.**

    ## 왜 이 경로가 더 위험한가

    수집을 **API 컨테이너 안에서** 돌린다. 수집이 쓰는 메모리가 그 컨테이너의 몫에서 나가므로,
    큰 소스 하나가 사용자 API를 함께 죽일 수 있다. 지금 쓰는 수집은 그것을 막으려고 소스마다
    컨테이너를 따로 띄우고 상한을 준다 — 이 저장소에는 수집이 기계 메모리를 모두 먹어 **기계가
    통째로 응답 불능이 된** 기록이 있고, 그 분리가 그 사고의 결과다.

    인증도 없다. 아무나 수집을 돌릴 수 있고, 그것은 대상 사이트에 요청을 보내는 일이다.

    ## 왜 지금 지우지 않는가

    오케스트레이터의 DAG는 아직 **멈춘 상태로 태어난다**(전환 중에 수집이 두 번 도는 것을 막기
    위해서다). 그 사이에 이 경로까지 없으면 손으로 수집을 돌릴 수단이 하나도 남지 않는다.
    DAG를 켜는 커밋에서 함께 지운다 — 그 짝은 설계 문서 8절이 소유한다.
    """
    job = service.create_job(payload.source)
    background_tasks.add_task(service.execute_job, str(job["_id"]))
    return to_crawl_job_read(job)


# `/{job_id}`보다 먼저 등록한다 — FastAPI는 등록 순서대로 경로를 맞춘다.
@router.get("/failures", response_model=CollectionFailureListResponse)
def list_collection_failures(
    source: Annotated[str | None, Query(description="이 소스의 기록만. 생략하면 전체")] = None,
    limit: Annotated[int, Query(ge=1, le=500, description="최대 건수")] = 100,
    service: CollectionFailureService = Depends(get_collection_failure_service),
) -> CollectionFailureListResponse:
    """수집 회차에서 저장되지 못한 항목의 기록을 최신순으로 돌려준다(보관 30일)."""
    return to_collection_failure_list(service.list_failures(source=source, limit=limit))


@router.get(
    "/{job_id}",
    response_model=CrawlJobRead,
    responses=NOT_FOUND_RESPONSE,
    # 트리거와 짝이다 — 돌릴 수 없으면 조회할 것도 없다. 이력은 대시보드가 보여 준다.
    deprecated=True,
)
def get_crawl_job(
    job_id: str, service: CrawlJobService = Depends(get_crawl_job_service)
) -> CrawlJobRead:
    job = service.get_job(job_id)
    return to_crawl_job_read(job)
