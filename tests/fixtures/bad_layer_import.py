"""
`layer_imports` 규칙(레이어 간 import 방향)용 "위반" 픽스처.

역할/범위: 실제 도메인 모듈이 아니다 — `tests/unit/test_layer_imports.py`가 검사기가 금지된
import를 잡아내는지 확인하려고 참조하는 가짜 모듈이다. 앱에는 등록되지 않는다.
"""

import pymongo

from src.infra.repositories.raw_repository import RawRepository

__all__ = ["RawRepository", "pymongo"]
