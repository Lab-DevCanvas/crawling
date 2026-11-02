"""
`/crawl-jobs` 응답 변환기 — `CrawlJobService`가 돌려준 MongoDB 문서(dict)를 HTTP 응답 모델로 바꾼다.

역할/범위: 라우터(`src/api/routers/crawl_jobs.py`)는 서비스 호출 결과를 여기 함수에 넘기기만 하고,
`_id` → `id` 문자열 변환은 이 모듈이 맡는다. 응답 모델 정의 자체는 `src/api/schemas/crawl_job.py`에
있고, 이 모듈은 문서 → 모델 매핑만 한다(비즈니스 규칙이나 DB 조회는 하지 않는다 — 순수 함수라
FastAPI 앱 없이 단위 테스트할 수 있다).
"""

from collections.abc import Mapping, Sequence
from typing import Any

from src.api.schemas.crawl_job import (
    CollectionFailureListResponse,
    CollectionFailureRead,
    CrawlJobRead,
)


def to_crawl_job_read(doc: Mapping[str, Any]) -> CrawlJobRead:
    """MongoDB 문서 → `CrawlJobRead`. `_id`(ObjectId)는 문자열 `id`로 바꾸고 나머지 필드는 그대로
    옮긴다(작업 진행에 따라 `started_at`/`finished_at`/`result`/`error`는 아직 없을 수 있고, 그때는
    스키마 기본값 `None`이 쓰인다)."""
    fields = {k: v for k, v in doc.items() if k != "_id"}
    return CrawlJobRead(id=str(doc["_id"]), **fields)


def to_collection_failure_list(docs: Sequence[Mapping[str, Any]]) -> CollectionFailureListResponse:
    """실패 기록 문서 목록 → 응답 모델."""
    return CollectionFailureListResponse(
        items=[
            CollectionFailureRead(
                id=str(doc["_id"]), **{k: v for k, v in doc.items() if k != "_id"}
            )
            for doc in docs
        ]
    )
