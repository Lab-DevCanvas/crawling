"""
`src/core/types/opportunity/enums.py`(Opportunity 어휘의 단일 출처) 계약 테스트.

역할/범위: 값 하나하나가 옳은지는 여기서 다루지 않는다(그건 사람이 정하는 어휘다). 대신 **어휘
전체가 지켜야 하는 성질**을 고정한다 — 표기 규칙, 값 중복 없음, 개편 전 분류와의 대응 완전성.
이 셋이 깨지면 저장된 값과 클라이언트 타입이 조용히 어긋난다.
"""

import re
from enum import StrEnum

import pytest

from src.core.services.refinement.categorization import CATEGORY_CHOICES
from src.core.types.opportunity import enums as opportunity_enums
from src.core.types.opportunity.enums import LEGACY_CATEGORY_TO_TYPE, OpportunityType

# 영문 대문자 + 숫자 + 밑줄만. 밑줄로 시작하거나 끝나지 않고, 밑줄이 연달아 오지 않는다.
_UPPER_SNAKE = re.compile(r"^[A-Z][A-Z0-9]*(_[A-Z0-9]+)*$")


def _all_enums() -> list[type[StrEnum]]:
    """모듈이 정의한 StrEnum 전부 — 새 ENUM을 추가해도 목록을 손으로 늘리지 않아도 되게."""
    return [
        obj
        for obj in vars(opportunity_enums).values()
        if isinstance(obj, type) and issubclass(obj, StrEnum) and obj is not StrEnum
    ]


def test_module_actually_defines_enums():
    """`_all_enums()`가 빈 목록을 돌려주면 아래 테스트들이 전부 공회전한다 — 그 함정을 막는다."""
    assert len(_all_enums()) >= 15


@pytest.mark.parametrize("enum_cls", _all_enums(), ids=lambda c: c.__name__)
def test_every_value_is_upper_snake_ascii(enum_cls):
    """표기 규칙을 기계가 강제한다 — 한국어 값이나 소문자·하이픈 표기가 섞이면 실패한다.

    저장 값과 표시 문자열을 분리하기 위한 규칙이다(모듈 docstring 참고). 사람이 지키기로만 하면
    반드시 한 군데가 어긋나고, 어긋난 값은 이미 저장된 뒤에야 드러난다.
    """
    for member in enum_cls:
        assert _UPPER_SNAKE.match(member.value), (
            f"{enum_cls.__name__}.{member.name} = {member.value!r} — "
            "값은 영문 대문자 스네이크여야 한다"
        )


@pytest.mark.parametrize("enum_cls", _all_enums(), ids=lambda c: c.__name__)
def test_member_name_and_value_match(enum_cls):
    """이름과 값이 다르면 코드로 읽을 때와 저장된 데이터가 달라 보인다 — 항상 같게 둔다."""
    for member in enum_cls:
        assert member.name == member.value, f"{enum_cls.__name__}.{member.name} != {member.value!r}"


@pytest.mark.parametrize("enum_cls", _all_enums(), ids=lambda c: c.__name__)
def test_no_duplicate_values_within_an_enum(enum_cls):
    """StrEnum은 같은 값을 두 번 쓰면 별칭으로 삼켜 조용히 멤버 하나가 사라진다."""
    values = [member.value for member in enum_cls]
    assert len(values) == len(set(values)), f"{enum_cls.__name__}에 중복 값: {values}"


def test_legacy_categories_are_all_mapped():
    """개편 전 분류 전부가 새 유형으로 대응돼야 한다 — 하나라도 빠지면 이관에서 그 문서가
    유형 없이 남는다. 대응표를 손으로 적었으므로 기존 목록과 대조해 낡는 것을 막는다."""
    missing = set(CATEGORY_CHOICES) - set(LEGACY_CATEGORY_TO_TYPE)
    assert missing == set(), f"새 유형으로 대응되지 않은 개편 전 분류: {sorted(missing)}"


def test_legacy_mapping_has_no_unknown_source_values():
    """반대 방향 — 이제 쓰이지 않는 분류가 대응표에 남아 있으면 그것도 드리프트다."""
    unknown = set(LEGACY_CATEGORY_TO_TYPE) - set(CATEGORY_CHOICES)
    assert unknown == set(), f"개편 전 분류 목록에 없는 키가 대응표에 있다: {sorted(unknown)}"


def test_legacy_mapping_targets_are_valid_types():
    for legacy, mapped in LEGACY_CATEGORY_TO_TYPE.items():
        assert isinstance(mapped, OpportunityType), f"{legacy} -> {mapped!r}"


def test_period_type_and_status_share_the_always_open_spelling():
    """상시 모집은 기간 종류와 계산된 상태 양쪽에 나타난다. 두 철자가 갈리면 상태를 계산하는
    쪽이 문자열을 변환해야 하고, 그 변환이 또 하나의 어긋날 자리가 된다."""
    assert opportunity_enums.PeriodType.ALWAYS_OPEN.value == (
        opportunity_enums.OpportunityStatus.ALWAYS_OPEN.value
    )
