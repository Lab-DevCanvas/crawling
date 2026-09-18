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

from src.core.types.persistence.raw import RAW_DTO_MAP
from src.collectors.registry import NATIVE_ID_FALLBACK_ALLOWLIST, SOURCE_REGISTRY, _build_registry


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


def test_every_source_has_native_id_or_is_on_the_fallback_allowlist():
    """native_id_field가 None인 소스는 title+detail_url 해시로 폴백한다(의도적 설계일 수 있음).
    하지만 신규 collector 추가 시 이 필드 등록을 깜빡한 경우도 조용히 통과해버리므로, "의도적으로
    폴백을 쓰기로 확정한 소스"는 NATIVE_ID_FALLBACK_ALLOWLIST에 명시하게 강제한다 — 허용목록에
    없는데 native_id_field가 비어있으면 이 테스트가 실패해 등록 누락을 드러낸다."""
    for name, spec in SOURCE_REGISTRY.items():
        if spec.native_id_field is None:
            assert name in NATIVE_ID_FALLBACK_ALLOWLIST, (
                f"'{name}'의 native_id_field가 비어있는데 NATIVE_ID_FALLBACK_ALLOWLIST에 없다 — "
                f"해시 dedup 폴백을 의도한 것이라면 src/collectors/registry.py의 허용목록에 이유와 함께 "
                f"추가하고, 등록을 깜빡한 것이라면 _NATIVE_ID_FIELDS에 실제 고유 ID 필드를 채워라."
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
