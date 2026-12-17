"""
고리가 쓴 시험을 **인정하는 조건** — 판정만 한다.

역할/범위: 시험을 네 번 돌린 결과를 받아 그 시험이 무엇을 지키는지 판정한다. 실제로 돌리는 일은
고리가 맡는다 — 여기에는 pytest도 디스크도 없다.

## 심판 모형 단독으로는 안 된다

조사한 사례에서 생성된 시험을 모형 판정자에게만 맡기면 **결함 있는 시험을 승인했다.** 시험이
그럴듯해 보이는 것과 무엇인가를 지키는 것은 다른 일이고, 전자는 글이라서 모형이 잘한다. 그래서
여기서는 글을 보지 않고 **돌린 결과만** 본다.

## 네 번 돌린다

| 무엇을 | 어디서 | 기대 |
|---|---|---|
| 새로 쓴 시험 | 고치기 **전** 코드 | **빨강** |
| 새로 쓴 시험 | 고친 뒤 코드 | 초록 |
| 기존 전체 | 고치기 **전** 코드 | 초록 |
| 기존 전체 | 고친 뒤 코드 | 초록 |

첫 줄이 이 고리의 핵심이다. 고치기 전에도 초록인 시험은 **아무것도 지키지 않으면서 통과만
만든다** — 고장과 이어지지 않은 자리를 보고 있다는 뜻이고, 그 상태에서 수정을 되돌려도 아무 일도
일어나지 않는다.

세 번째 줄을 함께 보는 이유: 고치기 전에 이미 빨간 자리가 있으면 고친 뒤의 빨강이 **내 변경 때문인지
원래 그랬는지** 가릴 수 없다. 그 상태로 회차를 받아들이면 고리가 남이 깬 것을 자기가 고쳤다고
기록하거나, 자기가 깬 것을 원래 그랬다고 넘긴다.

## 코드를 고치면 시험이 따라와야 한다

고친 것을 지키는 유일한 장치가 시험이다. 시험 없이 들어간 수정은 다음 회차에 같은 자리가 다시
깨져도 아무 신호를 내지 않는다 — 그러면 고리는 같은 고장을 영원히 다시 고친다. 문서만 바뀐 묶음은
요구하지 않는다(규약이 끌고 오는 파일이다).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

#: 시험이 따라와야 하는 변경 자리. `fences._NEEDS_RATIONALE`와 같은 범위다 — 근거를 요구하는
#: 자리와 시험을 요구하는 자리가 같아야 한다. 다르면 둘 중 하나로 빠져나가는 길이 생긴다.
CODE_PREFIXES = ("src/", "scripts/", "dags/")
TEST_PREFIX = "tests/"


class Result(Enum):
    """한 번 돌린 결과."""

    GREEN = "green"
    RED = "red"
    #: 돌리지 않았다. **통과로 세지 않는다** — 확인하지 않은 것과 확인해서 괜찮은 것은 다르다.
    NOT_RUN = "not_run"


@dataclass(frozen=True)
class Observations:
    """네 번 돌린 결과. 기본값을 `NOT_RUN`으로 두는 이유는 적지 않은 것이 통과가 되지 않게 하는
    것이다 — 기본값이 초록이면 아무것도 돌리지 않은 회차가 가장 깨끗해 보인다."""

    #: 새로 쓴 시험을 **고치기 전** 코드에서 돌린 결과. 빨강이어야 한다.
    new_tests_before_fix: Result = Result.NOT_RUN
    #: 새로 쓴 시험을 고친 뒤 코드에서 돌린 결과. 초록이어야 한다.
    new_tests_after_fix: Result = Result.NOT_RUN
    #: 기존 시험 전체를 **고치기 전** 코드에서 돌린 결과. 초록이어야 한다.
    suite_before_fix: Result = Result.NOT_RUN
    #: 기존 시험 전체를 고친 뒤 코드에서 돌린 결과. 초록이어야 한다.
    suite_after_fix: Result = Result.NOT_RUN
    #: 고친 뒤에 빨간 시험의 이름과 사유. 판정에는 쓰지 않고, 다시 고칠 때와 사람에게 알릴 때 쓴다.
    failures: str = ""


def _expect(actual: Result, wanted: Result, what: str, why: str) -> list[str]:
    if actual is wanted:
        return []
    if actual is Result.NOT_RUN:
        return [f"{what}를 돌리지 않았다 — 확인하지 않은 것을 통과로 세지 않는다. {why}"]
    return [f"{what}가 {actual.value}이다 — {why}"]


def evidence_problems(observations: Observations) -> list[str]:
    """시험이 무엇인가를 지키고 있는가. 비어 있으면 그 시험을 인정한다."""
    return (
        _expect(
            observations.new_tests_before_fix,
            Result.RED,
            "새 시험을 고치기 전 코드에서",
            "고치기 전에도 통과하는 시험은 아무것도 지키지 않으면서 통과만 만든다. "
            "고장과 이어진 자리를 보고 있는지 다시 볼 것.",
        )
        + _expect(
            observations.new_tests_after_fix,
            Result.GREEN,
            "새 시험을 고친 뒤 코드에서",
            "수정이 그 시험을 통과시키지 못했다 — 고친 것과 시험이 서로 다른 것을 보고 있다.",
        )
        + _expect(
            observations.suite_before_fix,
            Result.GREEN,
            "기존 시험 전체를 고치기 전 코드에서",
            "이미 빨간 자리가 있으면 고친 뒤의 빨강이 이 변경 때문인지 원래 그랬는지 가릴 수 없다.",
        )
        + _expect(
            observations.suite_after_fix,
            Result.GREEN,
            "기존 시험 전체를 고친 뒤 코드에서",
            "수정이 다른 것을 깼다 — 고친 고장보다 그쪽이 클 수 있다.",
        )
    )


def revert_went_red(observations: Observations) -> bool | None:
    """원장(`ledger.RepairRun.revert_went_red`)에 적을 값.

    돌리지 않은 자리가 있으면 `None`이다 — 원장이 `None`을 통과로 세지 않으므로, 확인하지 않은
    회차가 확인한 회차처럼 기록되는 길이 없다.
    """
    if (
        observations.new_tests_before_fix is Result.NOT_RUN
        or observations.new_tests_after_fix is Result.NOT_RUN
    ):
        return None
    return (
        observations.new_tests_before_fix is Result.RED
        and observations.new_tests_after_fix is Result.GREEN
    )


def missing_tests(changed_paths: list[str]) -> list[str]:
    """코드를 고쳤는데 시험이 따라오지 않았는가.

    어느 시험이 어느 변경을 지키는지까지는 묶지 않는다 — 그 짝을 기계가 정확히 맞출 수 없고,
    맞추라고 요구하면 그럴듯한 짝을 적는 길이 열린다. 대신 **고치기 전에 빨갰는가**(위의 표
    첫 줄)가 그 짝을 실행으로 확인한다.
    """
    normalized = [path.replace("\\", "/") for path in changed_paths]
    code = [path for path in normalized if path.startswith(CODE_PREFIXES)]
    tests = [path for path in normalized if path.startswith(TEST_PREFIX)]
    if code and not tests:
        return [
            f"코드 {len(code)}개를 고쳤는데 시험이 하나도 따라오지 않았다 — 고친 것을 지키는 "
            f"유일한 장치가 시험이고, 없으면 같은 자리가 다시 깨져도 아무 신호가 나지 않는다."
        ]
    return []
