"""
검색이 적은 단계 관측을 모아 증거로 바꾼다 — 담는 쪽과 증거 형식의 유일한 해석 지점.

역할/범위: 검색 경로가 `SearchStageRecorderPort`로 적은 것을 요청별로 모으고, 증거 파일의
단계 블록과 `StageObservation`을 서로 옮긴다. 무엇을 재는지는 `rag.py`가, 왜 재는지는
docs/evaluation-platform.md 4절이 소유한다.

## 왜 저장소가 아니라 메모리인가

요청별 추적을 내보내지 않기로 했다. 관측은 **한 회차 안에서만** 쓸모가 있다 — 그 회차의
질문들을 돌려 증거를 만들고 나면 남길 이유가 없고, 남기면 추적 저장소를 만든 것이 된다.
그래서 모으는 자리는 회차가 들고 있는 객체이고, 운영 조립은 이것을 **끼우지 않는다**.

## 왜 읽는 쪽이 순서를 검사하는가

단계 이름이 틀리거나 순서가 뒤집히면 지표는 여전히 숫자를 낸다 — 다만 "어느 단계가 떨궜나"가
저장소에 없는 이름을 가리킨다. 적는 쪽에서 거절하면 그 실패가 검색 경로의 실패가 되므로(적는
일은 검색의 전제가 아니다), **증거를 꺼내는 시점**에 거절한다. 숫자가 나오기 전이다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from src.core.services.evaluation.rag import StageCall, StageObservation
from src.shared.config.variants import OBSERVED_STAGE_ORDER
from src.shared.errors.base import ConflictError


class StageOrderError(ConflictError):
    """적힌 단계 이름이 선언에 없거나, 선언된 순서를 거스른다."""

    code = "EVALUATION_STAGE_ORDER"


def order_problem(names: Sequence[str]) -> str | None:
    """적힌 이름들이 선언된 순서의 **부분열**인지 본다. 말이 되면 None.

    "전부 있는가"가 아닌 이유: 조합에 따라 돌지 않는 단계가 있다(공급자가 없으면 관련성·재정렬은
    빠진다). 부분열로 보면 꺼 둔 단계는 통과하고, 틀린 이름과 뒤집힌 순서는 걸린다.
    """
    remaining = list(OBSERVED_STAGE_ORDER)
    for name in names:
        if name not in OBSERVED_STAGE_ORDER:
            return f"선언에 없는 단계 이름: {name}"
        if name not in remaining:
            return f"선언된 순서를 거스른다: {name} (순서: {', '.join(OBSERVED_STAGE_ORDER)})"
        remaining = remaining[remaining.index(name) + 1 :]
    return None


def stage_payload(observation: StageObservation) -> dict[str, Any]:
    """증거 파일에 싣는 모양. 읽는 쪽은 `stage_from_payload`다."""
    return {
        "name": observation.name,
        "entered": list(observation.entered),
        "left": list(observation.left),
        "elapsed_ms": observation.elapsed_ms,
    }


def stage_from_payload(payload: Mapping[str, Any]) -> StageObservation:
    """증거 파일의 단계 블록 하나를 관측으로 읽는다.

    `elapsed_ms`가 없으면 None이다 — 0으로 채우면 "빨랐다"로 읽힌다.
    """
    return StageObservation(
        name=payload["name"],
        entered=tuple(payload.get("entered", ())),
        left=tuple(payload.get("left", ())),
        elapsed_ms=payload.get("elapsed_ms"),
    )


class StageCollector:
    """한 회차가 돌린 요청들의 단계 관측.

    `SearchStageRecorderPort`를 만족한다. 메모리에만 쌓이므로 **회차와 함께 사라진다** — 요청
    경로에 끼우면 프로세스가 사는 동안 자란다. 끼우지 않는 것이 기본값인 이유다.
    """

    def __init__(self) -> None:
        self._by_request: dict[str, list[StageObservation]] = {}

    def observe(
        self,
        *,
        request_id: str,
        name: str,
        entered: Sequence[str],
        left: Sequence[str],
        elapsed_ms: float | None,
    ) -> None:
        self._by_request.setdefault(request_id, []).append(
            StageObservation(
                name=name, entered=tuple(entered), left=tuple(left), elapsed_ms=elapsed_ms
            )
        )

    def stages(self, request_id: str) -> tuple[StageObservation, ...]:
        """그 요청의 관측을 적힌 순서대로. 순서가 말이 되지 않으면 올린다."""
        observations = tuple(self._by_request.get(request_id, ()))
        problem = order_problem([observation.name for observation in observations])
        if problem is not None:
            raise StageOrderError(f"{request_id}: {problem}")
        return observations

    def requests(self) -> tuple[str, ...]:
        """관측이 있는 요청 식별자. 증거를 만드는 쪽이 훑는다."""
        return tuple(self._by_request)


def call_payload(call: StageCall) -> dict[str, Any]:
    """증거 파일에 싣는 모양. 키의 단일 출처는 `rag_evidence`이고 여기서는 값만 만든다."""
    return {"stage": call.stage, "attempt": call.attempt, "elapsed_ms": call.elapsed_ms}


class CallCollector:
    """한 회차가 돌린 요청들의 **공급자 호출 시간**.

    `SearchCallRecorderPort`를 만족한다. `StageCollector`와 따로 두는 이유: 둘이 재는 자리가
    다르다(후보를 떨구는 단계 / 공급자를 부르는 자리). 한 객체에 합치면 어느 목록이 어느
    뜻인지를 쓰는 쪽이 매번 가려야 하고, 한 번 틀리면 시간이 후보 수로 세어진다.

    메모리에만 쌓이므로 **회차와 함께 사라진다.** 요청 경로에 끼우면 프로세스가 사는 동안
    자란다 — 끼우지 않는 것이 기본값인 이유다.

    **단계 이름을 검사하지 않는다.** 공급자가 있는 자리는 후보를 떨구는 자리와 다른 목록이고
    (`STAGE_NAMES` vs `OBSERVED_STAGE_ORDER`), 호출이 감싸인 단계에는 둘 중 어느 목록에도
    없는 이름(`request`·`admission`)이 올 수 있다. 거절하면 그 회차의 시간이 통째로 사라지고,
    사라진 시간은 "빨랐다"로 읽힌다. 그래서 받아 적고, 지표가 단계별로 나눠 보여 준다.
    """

    def __init__(self) -> None:
        self._by_request: dict[str, list[StageCall]] = {}

    def observe_call(
        self,
        *,
        request_id: str,
        stage: str,
        attempt: int,
        elapsed_ms: float,
    ) -> None:
        self._by_request.setdefault(request_id, []).append(
            StageCall(stage=stage, attempt=attempt, elapsed_ms=elapsed_ms)
        )

    def calls(self, request_id: str) -> tuple[StageCall, ...]:
        """그 요청의 호출을 적힌 순서대로."""
        return tuple(self._by_request.get(request_id, ()))

    def requests(self) -> tuple[str, ...]:
        return tuple(self._by_request)
