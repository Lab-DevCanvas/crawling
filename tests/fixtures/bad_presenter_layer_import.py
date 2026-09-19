"""
`layer_imports` 규칙 중 `src/api/presenters/` 항목용 "위반" 픽스처.

역할/범위: 실제 presenter가 아니다 — `tests/unit/test_layer_imports.py`가 "presenter는 전달
방식도 조회도 모른다"는 규칙이 실제로 잡히는지 확인하려고 참조하는 가짜 모듈이다. 앱에는
등록되지 않는다.
"""

from fastapi import status

from src.api.services.activity_service import ActivityService

__all__ = ["ActivityService", "status"]
