"""
`/source-configs` 응답 변환기 — `SourceConfigService`가 돌려준 MongoDB 문서(dict)를 HTTP 응답
모델로 바꾼다.

역할/범위: 라우터(`src/api/routers/source_configs.py`)는 서비스 호출 결과를 여기 함수에 넘기기만
하고, 문서에서 응답 필드만 추려내는 일과 목록 응답 래퍼 조립은 이 모듈이 맡는다. 응답 모델 정의
자체는 `src/api/schemas/source_config.py`에 있고, 이 모듈은 문서 → 모델 매핑만 한다(비즈니스
규칙이나 DB 조회는 하지 않는다 — 순수 함수라 FastAPI 앱 없이 단위 테스트할 수 있다).

`source_configs` 문서는 `_id`처럼 응답 계약에 없는 필드를 함께 갖고 있으므로 `model_validate()`로
스키마에 선언된 필드만 추려낸다(pydantic 기본 동작이 나머지를 무시한다).
"""

from collections.abc import Iterable, Mapping
from typing import Any

from src.api.schemas.source_config import SourceConfigListResponse, SourceConfigRead


def to_source_config_read(doc: Mapping[str, Any]) -> SourceConfigRead:
    """MongoDB 문서 → `SourceConfigRead`. 문서의 `source_id`가 그대로 식별자이므로 `_id`는 응답에
    쓰지 않는다(다른 도메인과 달리 `id` 필드로 노출하지 않는다)."""
    return SourceConfigRead.model_validate(dict(doc))


def to_source_config_list_response(docs: Iterable[Mapping[str, Any]]) -> SourceConfigListResponse:
    """`GET /source-configs` 목록 응답. 등록된 소스 수가 적어 페이지네이션 없이 전체를 담는다."""
    return SourceConfigListResponse(items=[to_source_config_read(d) for d in docs])
