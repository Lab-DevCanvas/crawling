"""
`layer_imports` 규칙의 "통과" 픽스처 — 금지된 import가 없는 도메인 모듈 예시.

역할/범위: 실제 도메인 모듈이 아니다 — `tests/unit/test_layer_imports.py`가 검사기의 오탐을
확인하려고 참조하는 가짜 모듈이다.
"""

from dataclasses import dataclass


@dataclass
class Thing:
    name: str
