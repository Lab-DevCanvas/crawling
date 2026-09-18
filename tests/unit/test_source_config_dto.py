"""
SourceConfig(src/core/types/persistence/source_config.py) ↔ SourceConfigRead(src/api/schemas/source_config.py)
필드명 집합 정합성 테스트 — test_common_activity_dto.py와 같은 목적의 테스트다.
"""

from dataclasses import fields as dataclass_fields

from src.api.schemas.source_config import SourceConfigRead
from src.core.types.persistence.source_config import SourceConfig


def test_source_config_and_source_config_read_share_the_same_field_set():
    dto_fields = {f.name for f in dataclass_fields(SourceConfig)}
    api_fields = set(SourceConfigRead.model_fields)
    assert dto_fields == api_fields
