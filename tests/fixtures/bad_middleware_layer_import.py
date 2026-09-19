"""
`layer_imports` 규칙 중 `src/api/middleware/` 항목용 "위반" 픽스처.

역할/범위: 실제 미들웨어가 아니다 — `tests/unit/test_layer_imports.py`가 "미들웨어는 특정 도메인도
DB 연결도 모른다"는 규칙이 실제로 잡히는지 확인하려고 참조하는 가짜 모듈이다. 앱에는 등록되지
않는다.
"""

from src.api.schemas.activity import ActivityRead
from src.infra.db import get_db

__all__ = ["ActivityRead", "get_db"]
