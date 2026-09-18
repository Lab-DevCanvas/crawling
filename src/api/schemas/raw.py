"""
`/raw/{source}` 조회 API의 Pydantic 스키마.

역할/범위: 소스마다 필드가 다른 raw 항목의 응답 타입은 `RawItemResponse` 하나로 다룬다 — `source`
필드를 discriminator로 쓰는 판별 유니온이라, 소스별 필드가 openapi에 그대로 노출되면서도 엔드포인트는
named 모델 하나만 선언하면 된다(docs/layer-responsibilities.md의 "엔드포인트는 타입 없는 dict를
반환하지 않는다" 하드 규칙).

유니온 멤버(소스별 pydantic 모델)는 손으로 적지 않는다 — `src/core/types/persistence/raw/<source>.py`의
dataclass를 단일 진실로 두고 `python scripts/gen_raw_item_schemas.py`가
`src/shared/generated/raw_item_schemas.py`를 생성한다. 여기서는 그 생성물을 API 스키마 이름으로
재수출만 해서, 라우터가 `src/api/schemas/`의 모델만 참조한다는 규칙을 유지한다.
"""

from typing import Any

from pydantic import BaseModel

from src.shared.generated.raw_item_schemas import RAW_ITEM_MODELS, RawItemResponse

__all__ = [
    "RAW_ITEM_MODELS",
    "RawItemResponse",
    "RawListResponse",
    "RawVersionListResponse",
]


class RawListResponse(BaseModel):
    total: int
    items: list[RawItemResponse]


class RawVersionListResponse(BaseModel):
    """`GET /raw/{source}/{native_id}/versions` 응답 — 롤백 대상 후보 목록.

    `versions`는 과거(교체된) 버전만 오래된 순으로 담는다(현재 최신 버전은 별도로
    `GET /raw/{source}/{native_id}`로 조회 — 두 컬렉션을 합쳐야 전체 히스토리가 된다는
    RawRepository의 설계를 API 응답에도 그대로 반영, docs/mongodb-schema.md 참고).

    항목은 `RawItemResponse`가 아니라 저장 문서 원본(dict)이다 — 버전 이력 문서는 소스별 필드에
    더해 저장 메타데이터(`version`/`content_hash`/`raw_id`/`superseded_at` 등)와, 그 버전이
    수집되던 시점에만 존재했던 옛 필드까지 그대로 보존한다. 판별 유니온으로 검증하면 그 보존
    필드가 응답에서 사라지므로(원본 보존이라는 raw 컬렉션의 존재 이유와 충돌) 이 목록만은
    문서를 그대로 싣는다.
    """

    native_id: str
    versions: list[dict[str, Any]]
