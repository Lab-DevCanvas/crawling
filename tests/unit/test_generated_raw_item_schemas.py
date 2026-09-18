"""
src/shared/generated/raw_item_schemas.py ↔ 소스별 raw dataclass 정합성 테스트.

역할/범위: 소스별 응답 모델은 `python scripts/gen_raw_item_schemas.py`로
`src/core/types/persistence/raw/<source>.py`의 dataclass에서 재생성되는 파일이다 — dataclass에
필드를 더하거나 소스를 등록/삭제하고 재생성을 깜빡하면 이 테스트가 실패해 잡아낸다(생성 Enum의
`tests/unit/test_generated_source_enum.py`와 같은 안전장치).
"""

from dataclasses import fields as dataclass_fields
from pathlib import Path

import pytest

from scripts.gen_raw_item_schemas import OUTPUT_PATH, render_module
from src.collectors.registry import SOURCE_REGISTRY
from src.shared.generated.raw_item_schemas import RAW_ITEM_MODELS


def test_generated_file_matches_dataclasses():
    assert OUTPUT_PATH.read_text(encoding="utf-8") == render_module(), (
        "생성된 raw 응답 모델이 소스별 dataclass와 어긋났다 — "
        "python scripts/gen_raw_item_schemas.py로 재생성했는지 확인"
    )


def test_generated_models_cover_every_registered_source():
    assert set(RAW_ITEM_MODELS) == set(SOURCE_REGISTRY)


@pytest.mark.parametrize("source", sorted(SOURCE_REGISTRY))
def test_model_fields_match_dataclass_fields(source):
    """필드 이름과 순서가 dataclass와 같아야 한다 — 응답 JSON의 키 구성이 그대로 유지된다는 뜻."""
    dto = SOURCE_REGISTRY[source].dto
    assert list(RAW_ITEM_MODELS[source].model_fields) == [f.name for f in dataclass_fields(dto)]


def test_source_field_is_the_discriminator_literal():
    """`source`가 소스 이름으로 고정된 Literal이어야 판별 유니온이 모델을 가려낼 수 있다."""
    for source, model in RAW_ITEM_MODELS.items():
        assert model.model_fields["source"].annotation.__args__ == (source,)


def test_generated_file_is_marked_auto_generated():
    header = Path(OUTPUT_PATH).read_text(encoding="utf-8").splitlines()[1]
    assert "AUTO-GENERATED" in header
