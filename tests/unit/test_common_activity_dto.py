"""
CommonActivity(src/core/types/persistence/common_activity.py) ↔ ActivityRead(src/api/schemas/activity.py)
필드명 집합 정합성 테스트.

CommonActivity가 common_activities 스키마의 유일 진실이고 pydantic 모델은 그걸 참조해 검증만
담당한다는 원칙(src/core/types/persistence/common_activity.py 참고)이 실제로 지켜지는지, 즉 두 정의가
어긋나지 않는지를 자동으로 검증한다 — RAW_DTO_MAP과 SOURCE_REGISTRY의 정합성을 검증하는
tests/unit/test_raw_dto_registry.py와 같은 목적의 테스트다.
"""

from dataclasses import MISSING
from dataclasses import fields as dataclass_fields

from src.api.schemas.activity import ActivityRead
from src.core.types.persistence.common_activity import CommonActivity
from src.core.types.persistence.schema_versions import (
    CURRENT_PROCESSING_VERSION,
    CURRENT_SCHEMA_VERSION,
)
from src.infra.repositories.activity_dto_mapper import _SPECIAL_FIELDS, to_dto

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


# ── to_dto()의 복원 규칙 ────────────────────────────────────────────────────
#
# `ActivityDtoMapper.to_dto()`는 `_SPECIAL_FIELDS`에 없는 필드를 모두 `doc.get(f.name)`으로
# 복원한다. 그래서 문서에 키가 없을 때 `None`이 들어가는데, dataclass는 런타임 타입 검증이 없어
# 그대로 통과한다 — 리스트 필드에 `None`이 들어가도 조용히 넘어가고, 그 DTO를 순회하는 코드에서
# 한참 뒤에 터진다. 위의 필드명 집합 비교는 **이름만** 보므로 이 경로를 보지 못한다.
#
# 아래 두 테스트가 그 구멍을 막는다. 특히 마이그레이션이 기존 문서를 읽을 때 이 경로를 지나므로,
# 여기서 조용히 틀리면 옮겨진 데이터가 오염된다(docs/schema-redesign-plan.md의 준비 단계).


def _fields_needing_special_restoration() -> set[str]:
    """일반 규칙(`doc.get()`)으로 복원할 수 없는 필드 — 즉 `_SPECIAL_FIELDS`에 있어야 하는 것들.

    셋 중 하나라도 해당하면 특수 복원이 필요하다:
    1. `default_factory`가 있다(문서에 키가 없으면 `None`이 아니라 빈 컬렉션이어야 한다)
    2. 기본값이 `None`이 아니다(`doc.get()`의 `None`을 그대로 쓰면 기본값이 무시된다)
    3. 타입이 중첩 dataclass다(dict를 그대로 넣으면 dataclass 인스턴스가 아니다)
    """
    needing = set()
    for f in dataclass_fields(CommonActivity):
        has_factory = f.default_factory is not MISSING
        has_non_none_default = f.default is not MISSING and f.default is not None
        nested = any(
            name in str(f.type)
            for name in ("OrganizationInfo", "ApplicationInfo", "BenefitItem", "EligibilityRule")
        )
        if has_factory or has_non_none_default or nested:
            needing.add(f.name)
    return needing


def test_fields_needing_special_restoration_are_all_registered():
    """새 필드를 dataclass에만 추가하고 `_SPECIAL_FIELDS` 등록을 빠뜨리면 여기서 실패한다.

    등록을 빠뜨린 리스트 필드는 typed 조회에서 `None`으로 복원되고, 그 값을 순회하는 코드가
    `TypeError`로 터진다 — 그런데 필드명 집합 비교와 생성물 드리프트 검사는 전부 통과하므로
    이 테스트가 없으면 초록불 상태로 틀린 채 배포된다."""
    missing = _fields_needing_special_restoration() - set(_SPECIAL_FIELDS)
    assert missing == set(), (
        f"특수 복원이 필요한데 _SPECIAL_FIELDS에 없는 필드: {sorted(missing)} — "
        "src/infra/repositories/activity_dto_mapper.py의 _SPECIAL_FIELDS에 추가하고 "
        "to_dto()에 복원 규칙을 쓸 것"
    )


def test_to_dto_restores_defaults_from_an_empty_document():
    """필드가 하나도 없는 문서를 복원해도, 기본값이 있는 필드는 전부 그 기본값이 되어야 한다.

    위 테스트가 "등록했는가"를 보는 반면 이쪽은 "등록한 복원 규칙이 실제로 기본값을 만드는가"를
    본다 — `_SPECIAL_FIELDS`에 이름만 넣고 `to_dto()`에 규칙을 쓰지 않으면 그 필드는 아예
    kwargs에서 빠져 dataclass 기본값이 적용되므로 통과하지만, 규칙을 잘못 쓰면 여기서 걸린다."""
    dto = to_dto({})

    for f in dataclass_fields(CommonActivity):
        if f.default_factory is not MISSING:
            expected = f.default_factory()
        elif f.default is not MISSING:
            expected = f.default
        else:
            continue  # 기본값 없는 필수 필드는 빈 문서로 판정할 대상이 아니다
        assert getattr(dto, f.name) == expected, (
            f"{f.name}: 빈 문서 복원 결과가 dataclass 기본값과 다르다 "
            f"(기대 {expected!r}, 실제 {getattr(dto, f.name)!r})"
        )
