"""
`layer_imports` 규칙 중 `src/api/params/` 항목용 "위반" 픽스처.

역할/범위: 실제 params 모듈이 아니다 — `tests/unit/test_layer_imports.py`가 "params는 쿼리
파라미터 별칭만 정의한다"는 규칙이 실제로 잡히는지 확인하려고 참조하는 가짜 모듈이다. 별칭의
알맹이인 `fastapi.Query` import는 정당하므로 함께 두고, 그것이 오탐되지 않는 것도 같이 확인한다.
앱에는 등록되지 않는다.
"""

from fastapi import Query

from src.api.presenters.activity_presenter import to_activity_read
from src.infra.repositories.activity_repository import ActivityRepository

__all__ = ["ActivityRepository", "Query", "to_activity_read"]
