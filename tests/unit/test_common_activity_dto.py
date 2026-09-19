"""
CommonActivity(src/core/types/persistence/common_activity.py) ↔ ActivityRead(src/api/schemas/activity.py)
필드명 집합 정합성 테스트.

CommonActivity가 common_activities 스키마의 유일 진실이고 pydantic 모델은 그걸 참조해 검증만
담당한다는 원칙(src/core/types/persistence/common_activity.py 참고)이 실제로 지켜지는지, 즉 두 정의가
어긋나지 않는지를 자동으로 검증한다 — RAW_DTO_MAP과 SOURCE_REGISTRY의 정합성을 검증하는
tests/unit/test_raw_dto_registry.py와 같은 목적의 테스트다.
"""

from dataclasses import fields as dataclass_fields

from src.api.schemas.activity import ActivityRead
from src.core.types.persistence.common_activity import CommonActivity
from src.core.types.persistence.schema_versions import (
    CURRENT_PROCESSING_VERSION,
    CURRENT_SCHEMA_VERSION,
)

# ActivityRead는 CommonActivity에 없는 "id"(Mongo _id를 문자열로 변환한 API 전용 필드)를 하나 더 가진다.
_API_ONLY_FIELDS = {"id"}


def test_common_activity_and_activity_read_share_the_same_field_set():
    dto_fields = {f.name for f in dataclass_fields(CommonActivity)}
    api_fields = set(ActivityRead.model_fields) - _API_ONLY_FIELDS
    assert dto_fields == api_fields


def test_common_activity_is_a_dataclass_with_all_fields_typed():
    for f in dataclass_fields(CommonActivity):
        assert f.type is not None


def test_version_defaults_come_from_the_shared_constants():
    """schema_version/processing_version의 기본값은 schema_versions.py의 상수 하나에서만 온다 —
    dataclass나 API 모델이 리터럴을 따로 들고 있으면 상수를 올릴 때 조용히 어긋난다."""
    dto_defaults = {f.name: f.default for f in dataclass_fields(CommonActivity)}
    api_defaults = {
        name: ActivityRead.model_fields[name].default
        for name in ("schema_version", "processing_version")
    }

    assert dto_defaults["schema_version"] == CURRENT_SCHEMA_VERSION
    assert dto_defaults["processing_version"] == CURRENT_PROCESSING_VERSION
    assert api_defaults["schema_version"] == CURRENT_SCHEMA_VERSION
    assert api_defaults["processing_version"] == CURRENT_PROCESSING_VERSION
