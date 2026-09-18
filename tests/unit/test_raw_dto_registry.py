"""
src/collectors/registry.py 정합성 테스트 — "모든 수집 소스가 typed DTO를 갖는다"는 목표가
코드 변경으로 깨지지 않는지 자동으로 지킨다.

역할/범위:
- DTO 등록 누락은 src/collectors/registry.py의 `_build_registry()`가 import 시점에 바로
  ValueError로 막는다(값 자체는 항상 참이라 여기서 재검증하는 대신, 그 에러 메시지가
  실제로 무엇이 빠졌는지 알려주는지를 `test_missing_dto_raises_clear_error`로 검증한다).
- native_id_field 등록 누락은 예외가 나지 않고 해시 dedup으로 조용히 폴백하므로(의도적 설계),
  그 폴백이 "허용목록"에 없는 새 소스에서 조용히 발생하지 않는지를 여기서 검증한다
  (`test_every_source_has_native_id_or_is_on_the_fallback_allowlist`).
"""

from dataclasses import is_dataclass

import pytest

from src.collectors.registry import CONTENT_HASH_DEDUP_SOURCES, SOURCE_REGISTRY, _build_registry
from src.core.types.persistence.raw import RAW_DTO_MAP


def test_missing_dto_raises_clear_error():
    """_NATIVE_ID_FIELDS/SOURCE_NORMALIZERS에만 등록하고 RAW_DTO_MAP을 빠뜨리면, src/collectors/registry.py를
    import하는 아무 곳에서나 나는 설명 없는 KeyError 대신 무엇이 빠졌는지 알려주는 에러가 나야 한다."""
    import src.collectors.registry as reg

    original = dict(reg._NATIVE_ID_FIELDS)
    reg._NATIVE_ID_FIELDS["_test_only_missing_dto_source"] = "some_id"
    try:
        with pytest.raises(ValueError, match="_test_only_missing_dto_source"):
            _build_registry()
    finally:
        reg._NATIVE_ID_FIELDS.clear()
        reg._NATIVE_ID_FIELDS.update(original)


def test_every_source_declares_its_dedup_key():
    """dedup 키 규칙: 원본에 고유 ID가 있으면 그 필드를, 없으면 내용 해시를 쓴다. 내용 해시를 쓰는
    소스는 CONTENT_HASH_DEDUP_SOURCES에 이름이 있어야 한다 — native_id_field가 비어 있다는 사실만
    으로는 "원본에 ID가 없다"와 "등록을 빠뜨렸다"를 구분할 수 없기 때문이다."""
    for name, spec in SOURCE_REGISTRY.items():
        if spec.native_id_field is None:
            assert name in CONTENT_HASH_DEDUP_SOURCES, (
                f"'{name}'의 native_id_field가 비어있는데 CONTENT_HASH_DEDUP_SOURCES에 없다 — "
                f"원본에 고유 ID가 없어 내용 해시로 dedup하는 소스라면 src/collectors/registry.py의 "
                f"그 집합에 이유와 함께 추가하고, 등록을 빠뜨린 것이라면 _NATIVE_ID_FIELDS에 실제 "
                f"고유 ID 필드를 채워라."
            )


def test_every_registered_dto_is_a_dataclass():
    for source, dto_cls in RAW_DTO_MAP.items():
        assert is_dataclass(dto_cls), f"{source}의 DTO({dto_cls})가 dataclass가 아님"


def test_every_dto_declares_a_source_field():
    """모든 DTO는 최소한 source 필드는 가져야 한다(RawRepository가 채우는 공통 메타 필드
    source_native_id/first_collected_at/last_seen_at은 DTO에 넣지 않는다는 설계 — 이 필드들은
    저장 시점에 RawRepository가 부여하는 것이지 collector가 만드는 데이터가 아니기 때문)."""
    for source, dto_cls in RAW_DTO_MAP.items():
        field_names = {f.name for f in dto_cls.__dataclass_fields__.values()}
        assert "source" in field_names, f"{source}의 DTO에 source 필드가 없음"
