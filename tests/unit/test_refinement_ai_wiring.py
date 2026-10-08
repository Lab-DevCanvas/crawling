"""정제 호출부가 **실제 계약으로** 공급자를 부르는지 확인한다.

왜 따로 두는가: 호출부 테스트들은 공급자 자리에 `MagicMock`을 둔다. 그것은 어떤 인자 이름이든
받아들이므로, 인자 이름을 틀리거나 계약이 바뀌어도 그 테스트들은 그대로 통과한다. 실패는 배치가
한참 돌던 중 `TypeError`로 나타나고, 그것은 정제 예외가 아니라서 "한 항목의 실패가 배치를 죽이지
않는다"는 보호도 받지 못한다.

그래서 여기서는 **진짜 도메인 서비스**를 끼운다. 공급자 자리에만 기록용 가짜를 두고, 그 가짜는
능력 Port의 인자를 **이름으로 명시해** 받는다 — 이름이 어긋나면 그 자리에서 실패한다.
"""

from typing import Any

import pytest

from src.core.ports.refinement_ai import ExtractionResult
from src.core.services.refinement.categorization import classify_category
from src.core.services.refinement.eligibility import structure_eligibility
from src.core.services.refinement.structured_extraction import extract_structured_fields
from src.core.services.refinement.structured_extractor import StructuredExtractor


class _StrictProvider:
    """능력 Port의 인자를 이름으로 받는다 — `**kwargs`로 받지 않는 것이 이 가짜의 요점이다."""

    def __init__(self, result: dict[str, Any]) -> None:
        self.result = result
        self.calls: list[dict[str, Any]] = []

    def complete(
        self,
        *,
        task_name: str,
        task_instructions: str,
        system: str,
        user: str,
        output_schema: dict[str, Any],
        max_output_tokens: int,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "task_name": task_name,
                "task_instructions": task_instructions,
                "system": system,
                "user": user,
                "output_schema": output_schema,
                "max_output_tokens": max_output_tokens,
            }
        )
        return self.result


# 실제 수집 문서와 같은 모양을 쓴다 — 모양이 어긋나면 텍스트 추출 단계에서 건너뛰어
# 공급자를 아예 부르지 않고, 그러면 이 테스트가 배선을 확인하지 못한다.
_RAW_DOC = {
    "source": "bokjiro",
    "service_id": "WLF001",
    "title": "아이돌봄서비스",
    "department": "성평등가족부",
    "summary": "한 줄 요약",
    "detail_url": "https://example.com/1",
    "first_registered": None,
    "period_status": "ongoing",
    "period_start": None,
    "period_end": None,
    "period_basis": None,
    "raw_period_text": None,
    "target_detail": "만 12세 이하 아동",
    "selection_criteria": None,
    "service_content": None,
    "support_cycle": None,
    "provision_method": None,
    "life_cycle": None,
    "target_characteristic": None,
    "interest_theme": None,
    "apply_methods": None,
    "contact": None,
    "forms": None,
}


def _call_each(provider: _StrictProvider) -> None:
    extractor = StructuredExtractor(provider)
    extract_structured_fields("bokjiro", _RAW_DOC, extractor=extractor)
    classify_category("bokjiro", _RAW_DOC, extractor=extractor)
    structure_eligibility("만 19~34세 청년", extractor=extractor)


def test_all_three_callers_reach_the_provider_through_the_real_service():
    """하나라도 인자 이름이 어긋나면 여기서 TypeError로 드러난다."""
    provider = _StrictProvider({})

    _call_each(provider)

    assert len(provider.calls) == 3


def test_each_caller_names_its_own_task():
    """작업 이름이 겹치거나 비면 공급자 쪽에서 어느 작업인지 구분할 수 없다."""
    provider = _StrictProvider({})

    _call_each(provider)

    names = [call["task_name"] for call in provider.calls]
    assert len(set(names)) == 3
    assert all(name for name in names)


def test_each_caller_sends_a_schema_and_a_token_limit():
    provider = _StrictProvider({})

    _call_each(provider)

    for call in provider.calls:
        assert call["output_schema"].get("type") == "object"
        assert call["max_output_tokens"] > 0


def test_the_defense_is_applied_on_every_caller_path():
    """호출부마다 방어가 걸리는지 — 한 경로만 빠져도 그 경로가 인젝션에 열린다."""
    provider = _StrictProvider({})

    _call_each(provider)

    for call in provider.calls:
        assert "신뢰할 수 없는" in call["system"]
        assert call["user"].startswith("<UNTRUSTED_DOCUMENT>\n")
        assert "신뢰할 수 없는" not in call["user"]


def test_the_work_port_result_type_is_what_callers_expect():
    """도메인 서비스가 돌려주는 모양이 바뀌면 호출부 세 곳이 동시에 깨진다."""
    provider = _StrictProvider({"title": "제목"})

    result = StructuredExtractor(provider).extract(
        task_name="t",
        task_instructions="i",
        untrusted_document="원문",
        output_schema={"type": "object"},
    )

    assert isinstance(result, ExtractionResult)
    assert result.data == {"title": "제목"}


@pytest.mark.parametrize(
    "missing",
    ["task_name", "task_instructions", "system", "user", "output_schema", "max_output_tokens"],
)
def test_the_capability_contract_requires_every_argument(missing: str):
    """계약에서 인자 하나가 빠지면 공급자 구현이 그것을 못 받는다 — 그 전에 여기서 막는다."""
    arguments: dict[str, Any] = {
        "task_name": "t",
        "task_instructions": "i",
        "system": "s",
        "user": "u",
        "output_schema": {},
        "max_output_tokens": 1,
    }
    del arguments[missing]

    with pytest.raises(TypeError):
        _StrictProvider({}).complete(**arguments)
