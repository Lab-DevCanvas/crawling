"""
src/common/dto/raw/ 레지스트리 최소 테스트 — "모든 수집 소스가 typed DTO를 갖는다"는 목표
(사용자 요청, 2026-08-24)가 코드 변경으로 깨지지 않는지 자동으로 지킨다.

역할/범위: RAW_ID_FIELDS(src/common/repositories/raw_repository.py)와 RAW_DTO_MAP(이 폴더)의
source 키 집합이 정확히 일치하는지만 확인한다 — 신규 collector를 추가하면서 RAW_ID_FIELDS에는
등록했지만 DTO 작성을 깜빡하는 것(또는 그 반대)을 이 테스트가 잡아낸다.
"""

from dataclasses import is_dataclass

from src.common.dto.raw import RAW_DTO_MAP
from src.common.repositories.raw_repository import RAW_ID_FIELDS


def test_every_raw_source_has_a_registered_dto():
    assert set(RAW_DTO_MAP) == set(RAW_ID_FIELDS), (
        "RAW_ID_FIELDS와 RAW_DTO_MAP의 source 키가 어긋났다 — 신규 collector 추가 시 "
        "src/common/dto/raw/<source>.py 작성 + RAW_DTO_MAP 등록을 빠뜨리지 않았는지 확인"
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
