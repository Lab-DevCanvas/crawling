"""
`/raw/{source}` 응답 변환기 — `RawService`가 돌려준 원본 문서(dict)를 HTTP 응답 모델로 바꾼다.

역할/범위: 라우터(`src/api/routers/raw.py`)는 서비스 호출 결과를 여기 함수에 넘기기만 하고, 응답
모델 조립은 이 모듈이 맡는다. 응답 모델 정의 자체는 `src/api/schemas/raw.py`에 있다. raw 항목은
소스마다 필드가 다르므로 `source` 필드로 갈라지는 판별 유니온(`RawItemResponse`)으로 검증해서
싣는다 — 어떤 모델로 검증할지는 `TypeAdapter`가 `source` 값을 보고 고른다. 비즈니스 규칙이나 DB
조회는 하지 않는다 — 순수 함수라 FastAPI 앱 없이 단위 테스트할 수 있다.
"""

from collections.abc import Iterable, Mapping
from typing import Any

from pydantic import TypeAdapter

from src.api.schemas.raw import RawItemResponse, RawListResponse, RawVersionListResponse

# 판별 유니온 검증기 — 매 요청마다 새로 만들지 않도록 모듈 로드 시 한 번만 조립한다.
_RAW_ITEM_ADAPTER: TypeAdapter[RawItemResponse] = TypeAdapter(RawItemResponse)


def to_raw_item_response(item: Mapping[str, Any]) -> RawItemResponse:
    """단건 응답(`GET /raw/{source}/{native_id}`). `item`은 `RawService`가 소스별 dataclass를
    `asdict()`한 결과라 항상 그 소스 모델의 필드 전부를 담고 있다 — 필드가 더해지거나 빠지지 않고
    타입만 붙는다."""
    return _RAW_ITEM_ADAPTER.validate_python(dict(item))


def to_raw_list_response(items: Iterable[Mapping[str, Any]], total: int) -> RawListResponse:
    """오프셋 페이지네이션 목록 응답(`GET /raw/{source}`). `total`은 컬렉션 전체 건수이고,
    `items`는 현재 페이지 분량이다."""
    return RawListResponse(total=total, items=[to_raw_item_response(item) for item in items])


def to_raw_version_list_response(
    native_id: str, versions: Iterable[Mapping[str, Any]]
) -> RawVersionListResponse:
    """버전 이력 응답(`GET /raw/{source}/{native_id}/versions`). `versions`는 과거(교체된) 버전만
    오래된 순으로 담는다 — 현재 최신 버전은 포함되지 않는다. 저장 메타데이터와 옛 필드를 그대로
    보존하는 이유는 `RawVersionListResponse`의 docstring 참고."""
    return RawVersionListResponse(native_id=native_id, versions=[dict(v) for v in versions])
