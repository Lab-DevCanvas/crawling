"""
`/raw/{source}` 응답 변환기 — `RawService`가 돌려준 원본 문서 목록을 HTTP 응답 모델로 바꾼다.

역할/범위: 라우터(`src/api/routers/raw.py`)는 서비스 호출 결과를 여기 함수에 넘기기만 하고, 목록
래퍼 조립은 이 모듈이 맡는다. 응답 모델 정의 자체는 `src/api/schemas/raw.py`에 있다. raw 항목은
소스마다 필드가 다르므로 개별 항목은 dict 그대로 싣는다(이유는 그 스키마 모듈의 docstring 참고) —
이 모듈이 항목 내용을 손대지 않는 것도 같은 이유다. 비즈니스 규칙이나 DB 조회는 하지 않는다 —
순수 함수라 FastAPI 앱 없이 단위 테스트할 수 있다.
"""

from collections.abc import Iterable, Mapping
from typing import Any

from src.api.schemas.raw import RawListResponse, RawVersionListResponse


def to_raw_list_response(items: Iterable[Mapping[str, Any]], total: int) -> RawListResponse:
    """오프셋 페이지네이션 목록 응답(`GET /raw/{source}`). `total`은 컬렉션 전체 건수이고,
    `items`는 현재 페이지 분량이다."""
    return RawListResponse(total=total, items=[dict(item) for item in items])


def to_raw_version_list_response(
    native_id: str, versions: Iterable[Mapping[str, Any]]
) -> RawVersionListResponse:
    """버전 이력 응답(`GET /raw/{source}/{native_id}/versions`). `versions`는 과거(교체된) 버전만
    오래된 순으로 담는다 — 현재 최신 버전은 포함되지 않는다."""
    return RawVersionListResponse(native_id=native_id, versions=[dict(v) for v in versions])
