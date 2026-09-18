"""
`/raw/{source}` 조회 API의 Pydantic 스키마.

역할/범위: 소스마다 필드가 다르므로(정확한 필드는 src/core/types/persistence/raw/<source>.py의 dataclass가
코드/타입으로 이미 정의) API 응답은 dict 그대로 내려준다 — 11개 소스마다 별도 pydantic 모델을 API
계층에 중복 정의하지 않는다.
"""

from typing import Any

from pydantic import BaseModel


class RawListResponse(BaseModel):
    total: int
    items: list[dict[str, Any]]


class RawVersionListResponse(BaseModel):
    """`GET /raw/{source}/{native_id}/versions` 응답 — REQ-F-028 롤백 대상 후보 목록.

    `versions`는 과거(교체된) 버전만 오래된 순으로 담는다(현재 최신 버전은 별도로
    `GET /raw/{source}/{native_id}`로 조회 — 두 컬렉션을 합쳐야 전체 히스토리가 된다는
    RawRepository의 설계를 API 응답에도 그대로 반영, docs/mongodb-schema.md 참고)."""

    native_id: str
    versions: list[dict[str, Any]]
