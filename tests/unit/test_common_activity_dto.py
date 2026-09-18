"""
CommonActivity(src/core/types/persistence/common_activity.py) ↔ ActivityRead(src/api/schemas/activity.py)
필드명 집합 정합성 테스트.

CommonActivity가 common_activities 스키마의 유일 진실이고 pydantic 모델은 그걸 참조해 검증만
담당한다는 원칙(src/core/types/persistence/common_activity.py 참고)이 실제로 지켜지는지, 즉 두 정의가
어긋나지 않는지를 자동으로 검증한다 — RAW_DTO_MAP과 RAW_ID_FIELDS의 정합성을 검증하는
tests/unit/test_raw_dto_registry.py와 같은 목적의 테스트다.
"""

from dataclasses import fields as dataclass_fields

from src.api.schemas.activity import ActivityRead
from src.core.types.persistence.common_activity import CommonActivity

# ActivityRead는 CommonActivity에 없는 "id"(Mongo _id를 문자열로 변환한 API 전용 필드)를 하나 더 가진다.
_API_ONLY_FIELDS = {"id"}


def test_common_activity_and_activity_read_share_the_same_field_set():
    dto_fields = {f.name for f in dataclass_fields(CommonActivity)}
    api_fields = set(ActivityRead.model_fields) - _API_ONLY_FIELDS
    assert dto_fields == api_fields


def test_common_activity_is_a_dataclass_with_all_fields_typed():
    for f in dataclass_fields(CommonActivity):
        assert f.type is not None
