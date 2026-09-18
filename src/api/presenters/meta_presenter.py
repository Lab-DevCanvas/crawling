"""
`/health` 응답 모델 조립.

역할/범위: 설정값을 `HealthResponse`로 옮기는 순수 함수만 둔다. 라우터는 응답 모델을 직접
만들지 않는다(`docs/layer-responsibilities.md`).
"""

from __future__ import annotations

from src.api.schemas.meta import HealthResponse


def to_health_response(env: str) -> HealthResponse:
    """서버가 응답 가능한 상태임을 나타내는 생존 확인 응답을 만든다."""
    return HealthResponse(status="ok", env=env)
