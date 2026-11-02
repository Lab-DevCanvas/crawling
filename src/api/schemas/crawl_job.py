"""
`/crawl-jobs` 수동 크롤링 트리거 API의 Pydantic 스키마.

역할/범위: 요청/응답 바디의 유효성 검사·직렬화만 담당한다. 작업 문서 구조 자체(status 값 종류,
result/error 형태)는 `src/infra/repositories/crawl_job_repository.py`가 실제로 채우는 필드를 그대로
따른다 — 별도 dataclass로 이중 정의하지 않는다(작업 이력은 raw/common처럼 여러 소스가 공유하는
장기 스키마가 아니라 API 자체의 운영 데이터라 raw DTO 패턴을 적용할 필요가 적다고 판단).
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class CrawlJobCreate(BaseModel):
    """POST 요청 바디. `source`를 생략하거나 "all"로 보내면 전체 소스를 실행한다."""

    source: str | None = Field(
        default=None,
        description="특정 소스 하나(예: 'linkareer'). 생략하거나 'all'이면 등록된 전체 소스를 실행한다.",
    )


class CrawlJobRead(BaseModel):
    id: str = Field(..., description="Mongo _id를 문자열로 변환한 작업 id")
    source: str = Field(..., description="실행 대상 — 소스명 하나 또는 'all'")
    status: str = Field(..., description="pending | running | completed | partial | failed")
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    result: dict[str, Any] | None = Field(
        default=None, description="완료 시 수집 결과(건수 등). source='all'이면 소스별 결과 맵."
    )
    error: str | None = Field(default=None, description="실패 시 사유(마지막 예외 메시지)")


class CollectionFailureRead(BaseModel):
    """수집 회차에서 저장되지 못한 항목 하나."""

    id: str = Field(..., description="Mongo _id를 문자열로 변환한 값")
    source: str = Field(..., description="소스명")
    native_id: str = Field(
        ..., description="출처 사이트의 항목 ID. 목록 전체 실패는 'list:<목록명>'"
    )
    kind: str = Field(
        ..., description="transient(다음 회차에 나을 수 있음) | permanent(구조 변경 등)"
    )
    reason: str = Field(..., description="실패 사유(비밀값 제거됨)")
    occurred_at: datetime


class CollectionFailureListResponse(BaseModel):
    items: list[CollectionFailureRead]
