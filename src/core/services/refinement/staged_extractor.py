"""여러 공급자를 순서대로 엮어 작업 Port 하나를 만족시킨다.

역할/범위: 싸고 빠른 공급자에게 먼저 묻고, 그 결과가 쓸 만하지 않을 때만 비싼 공급자로 올린다.
정제 모듈은 이것이 몇 단계인지, 어느 공급자가 답했는지 모른다 — 작업 Port만 보기 때문이다.

## 왜 도메인에 두는가

"어떤 결과면 충분한가"는 품질 판단이고, 품질 기준은 이 제품이 정하는 것이다. 공급자 구현에
두면 공급자마다 기준이 달라지고, 조립 지점에 두면 배선과 정책이 한 덩어리가 되어 기준을 바꿀
때 배선을 건드려야 한다.

## 판정은 호출자가 준다

무엇을 "쓸 만하다"고 볼지는 작업마다 다르다 — 어떤 작업은 특정 필드가 채워졌는지가 기준이고,
어떤 작업은 공급자가 스스로 낸 확신도가 기준이다. 그래서 판정 함수를 받는다. 여기서 기준을
하나로 정해 버리면, 기준이 맞지 않는 작업은 이 구성을 쓰지 못하고 각자 다시 만든다.

## 올리지 않는 경우

마지막 단계까지 판정을 통과하지 못하면 **마지막 결과를 그대로 돌려준다**. 예외를 던지지 않는
이유: 정제는 배치이고, 한 항목의 품질 미달이 배치를 멈춰서는 안 된다. 품질이 모자란 결과는
호출부가 근거 검사로 걸러 검토 대상으로 보낸다(`quality_gate.py`).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from src.core.ports.refinement_ai import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    ExtractionResult,
    SchemaGuidedTextPort,
)
from src.core.services.refinement.structured_extractor import (
    build_system_prompt,
    wrap_untrusted_document,
)


def accept_when_all_fields_present(required: Sequence[str]) -> Callable[[dict[str, Any]], bool]:
    """주어진 필드가 모두 비어 있지 않으면 통과로 본다 — 흔한 판정 하나를 미리 만들어 둔다."""

    def accept(data: dict[str, Any]) -> bool:
        return all(data.get(field) not in (None, "", [], {}) for field in required)

    return accept


class StagedExtractor:
    """작업 Port 구현. 공급자를 순서대로 시도한다.

    방어는 `structured_extractor.py`의 것을 그대로 쓴다 — 단계가 몇 개든 공급자에게 가는 지시문과
    감싸기는 같아야 한다. 여기서 따로 만들면 단계 구성을 쓰는 경로만 방어가 달라진다.
    """

    def __init__(
        self,
        stages: Sequence[SchemaGuidedTextPort],
        accept: Callable[[dict[str, Any]], bool],
    ) -> None:
        if not stages:
            # 단계가 없으면 호출할 공급자가 없다. 그대로 두면 호출 시점에 빈 결과가 나와
            # "공급자가 빈 답을 줬다"로 오해된다 — 조립할 때 실패시킨다.
            raise ValueError("단계 구성에는 공급자가 하나 이상 필요하다")
        self._stages = tuple(stages)
        self._accept = accept

    def extract(
        self,
        *,
        task_name: str,
        task_instructions: str,
        untrusted_document: str,
        output_schema: dict[str, Any],
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
    ) -> ExtractionResult:
        system = build_system_prompt(task_instructions)
        user = wrap_untrusted_document(untrusted_document)

        data: dict[str, Any] = {}
        for provider in self._stages:
            data = provider.complete(
                task_name=task_name,
                task_instructions=task_instructions,
                system=system,
                user=user,
                output_schema=output_schema,
                max_output_tokens=max_output_tokens,
            )
            if self._accept(data):
                break
        return ExtractionResult(data=data)
