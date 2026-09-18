"""
src/shared/generated/raw_source_enum.py ↔ SOURCE_REGISTRY 정합성 테스트.

역할/범위: `RawSource`는 `python scripts/gen_source_enum.py`로 SOURCE_REGISTRY에서 재생성되는
파일이다 — 소스를 등록/삭제하고 재생성을 깜빡하면 이 테스트가 실패해 잡아낸다(수동 nomination 방식
Enum이 안고 있던 "레지스트리와 따로 논다" 드리프트를 막는 안전장치).
"""

from src.shared.generated.raw_source_enum import RawSource
from src.common.source_registry import SOURCE_REGISTRY


def test_generated_enum_matches_source_registry():
    generated = {member.value for member in RawSource}
    assert generated == set(SOURCE_REGISTRY), (
        "RawSource(생성된 Enum)와 SOURCE_REGISTRY의 소스 목록이 어긋났다 — "
        "python scripts/gen_source_enum.py로 재생성했는지 확인"
    )
