"""
`layer_imports` 규칙 중 `src/shared/observability/logging_setup.py`에 적용되는 `src/shared`
항목용 "위반" 픽스처.

역할/범위: 실제 로깅 구성 모듈이 아니다 — `tests/unit/test_layer_imports.py`가 "로깅 구성은 특정
도메인도 DB 연결도 전달 방식도 모른다"는 규칙이 실제로 잡히는지 확인하려고 참조하는 가짜
모듈이다. 설정 타입(`src.shared.config`)만 아는 실제 구성과 달리 금지 대상을 끌어온다. 앱에는
등록되지 않는다.
"""

from fastapi import FastAPI

from src.infra.db import get_db

__all__ = ["FastAPI", "get_db"]
