"""
`/raw/{source}` 조회 API의 Pydantic 스키마.

역할/범위: 소스마다 필드가 다르므로(정확한 필드는 src/common/dto/raw/<source>.py의 dataclass가
코드/타입으로 이미 정의) API 응답은 dict 그대로 내려준다 — 11개 소스마다 별도 pydantic 모델을 API
계층에 중복 정의하지 않는다.
"""

from typing import Any

from pydantic import BaseModel


class RawListResponse(BaseModel):
    total: int
    items: list[dict[str, Any]]
