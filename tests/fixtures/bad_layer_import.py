"""
`layer_imports` 규칙(레이어 간 import 방향)용 "위반" 픽스처.

역할/범위: 실제 도메인 모듈이 아니다 — `tests/unit/test_layer_imports.py`가 검사기가 금지된
import를 잡아내는지 확인하려고 참조하는 가짜 모듈이다. 앱에는 등록되지 않는다.
문서 저장소와 관계형 저장소 드라이버를 **둘 다** 담는다 — 규칙이 말하는 "저장 기술"에 둘 다
들어간다는 사실을 이 픽스처가 고정한다(`STORAGE_DRIVERS`).
"""

import pymongo
import sqlalchemy

from src.infra.repositories.raw_repository import RawRepository

__all__ = ["RawRepository", "pymongo", "sqlalchemy"]
