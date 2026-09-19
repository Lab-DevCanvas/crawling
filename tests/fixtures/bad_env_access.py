"""
환경변수 직접 읽기 검사용 "위반" 픽스처.

이 파일은 실제로 쓰이는 모듈이 아니다 — `tests/unit/test_env_access.py`가 검사기의 검출을
확인하려고 읽는 가짜 모듈이다. 그래서 이 파일만은 검사기의 예외 목록
(`scripts/checks/env_access.py`의 `EXEMPT`)에 들어가 있다.
"""

import os
from os import getenv

API_BASE_URL = os.environ.get("API_BASE_URL", "http://localhost:8000")
MONGODB_URI = os.getenv("MONGODB_URI")
ANTHROPIC_API_KEY = getenv("ANTHROPIC_API_KEY")
