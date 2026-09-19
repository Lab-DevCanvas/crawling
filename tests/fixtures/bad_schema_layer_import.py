"""
`layer_imports` 규칙 중 `src/api/schemas/` 항목용 "위반" 픽스처.

역할/범위: 실제 스키마 모듈이 아니다 — `tests/unit/test_layer_imports.py`가 "요청/응답 모델은
DB 저장 형식과 별개로 정의한다"는 규칙이 실제로 잡히는지 확인하려고 참조하는 가짜 모듈이다.
앱에는 등록되지 않는다.
"""

from bson import ObjectId

from src.infra.repositories.raw_repository import RawRepository

__all__ = ["ObjectId", "RawRepository"]
