"""
`layer_imports` 규칙 중 `src/api/responses/` 항목용 "위반" 픽스처.

역할/범위: 실제 responses 모듈이 아니다 — `tests/unit/test_layer_imports.py`가 "responses는 에러
응답 문서화 상수만 둔다"는 규칙이 실제로 잡히는지 확인하려고 참조하는 가짜 모듈이다. 상태코드
상수를 쓰는 `fastapi` import는 정당하므로 함께 두고, 그것이 오탐되지 않는 것도 같이 확인한다.
앱에는 등록되지 않는다.
"""

from fastapi import status

from src.api.errors.problem_details import problem_response
from src.api.services.activity_service import ActivityService

__all__ = ["ActivityService", "problem_response", "status"]
