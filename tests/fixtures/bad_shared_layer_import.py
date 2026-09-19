"""
`layer_imports` 규칙 중 `src/shared/` 항목용 "위반" 픽스처.

역할/범위: 실제 공용 모듈이 아니다 — `tests/unit/test_layer_imports.py`가 "shared는 다른 계층을
하나도 모른다"는 규칙이 실제로 잡히는지 확인하려고 참조하는 가짜 모듈이다. 앱에는 등록되지 않는다.
"""

from fastapi import status

from src.core.types.persistence.source_config import COLLECTION_TYPES

__all__ = ["COLLECTION_TYPES", "status"]
