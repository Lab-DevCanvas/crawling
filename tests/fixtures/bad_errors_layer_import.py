"""
`layer_imports` 규칙 중 `src/api/errors/` 항목용 "위반" 픽스처.

역할/범위: 실제 에러 핸들러가 아니다 — `tests/unit/test_layer_imports.py`가 "에러 핸들러는 조회도
비즈니스 규칙도 모른다"는 규칙이 실제로 잡히는지 확인하려고 참조하는 가짜 모듈이다. 앱에는
등록되지 않는다.
"""

import bson

from src.api.services.raw_service import RawService

__all__ = ["RawService", "bson"]
