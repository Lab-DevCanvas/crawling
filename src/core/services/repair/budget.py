"""
회차를 **몇 번까지 다시 들어가는가**와 **어떤 자격증명으로 도는가** — 판정만 한다.

역할/범위: 상태를 받아 "다시 들어가도 되는가"를 돌려준다. 실제로 멈추는 일은 부르는 쪽이 한다.

## 상한을 모형 밖에 두는 이유

조사한 사례에서, 목표 다섯 개 뒤에 멈추라는 지시를 받은 고리가 스물여섯 개를 돌았다. 상한은
지시가 아니라 코드여야 한다. 그리고 **고리가 시작되기 전에** 정해져 있어야 한다 — 돌면서 정하면
"조금만 더"가 상한을 먹는다.

## 상한의 뜻이 돈이 아니다

n=2로 둔 이유는 비용이 아니다. 같은 고장에 두 번 실패한 고리는 세 번째에도 같은 길로 간다 —
사람이 보는 것이 더 싸다. 상한은 **예산이 아니라 포기 시점**이다.
"""

from __future__ import annotations

from dataclasses import dataclass

#: 한 고장에 다시 들어갈 수 있는 횟수. 이 값을 고리가 읽기만 하고 바꿀 수 없어야 한다 —
#: `src/core/services/repair/`가 고리의 읽기 전용 자리인 이유다(`fences.READ_ONLY`).
MAX_ATTEMPTS = 2


@dataclass(frozen=True)
class LoopState:
    """한 고장에 대해 지금까지 있었던 일."""

    #: 지금까지 시도한 횟수.
    attempts: int
    #: 마지막으로 모든 검사를 통과한 상태의 커밋. 포기할 때 여기로 돌아간다.
    last_accepted: str | None
    #: 배포 뒤 검증까지 통과했는가.
    verified: bool = False


@dataclass(frozen=True)
class Decision:
    """다음에 무엇을 할지."""

    #: `"retry"`, `"stop"`(통과), `"rollback"`(상한 소진) 중 하나.
    action: str
    reason: str


def decide(state: LoopState) -> Decision:
    """다시 들어갈지, 멈출지, 되돌릴지.

    상한을 다 썼을 때 **마지막으로 통과한 상태를 지키는** 이유: 고치려던 고장보다 고치다 만 상태가
    더 나쁘다. 조사한 사례가 같은 결론이었다 — 예산이 끝나면 마지막으로 받아들인 상태를 남긴다.
    """
    if state.verified:
        return Decision("stop", "배포 뒤 검증까지 통과했다")
    if state.attempts < MAX_ATTEMPTS:
        return Decision(
            "retry", f"{state.attempts + 1}번째 시도 (상한 {MAX_ATTEMPTS})"
        )
    if state.last_accepted is None:
        return Decision(
            "rollback",
            f"상한 {MAX_ATTEMPTS}회를 다 썼고 돌아갈 통과 상태가 없다 — 아무것도 반영하지 않는다",
        )
    return Decision(
        "rollback",
        f"상한 {MAX_ATTEMPTS}회를 다 썼다 — {state.last_accepted}로 되돌리고 사람에게 넘긴다",
    )


#: 고리의 자격증명이 들어 있어야 하는 변수. 정제 배치와 **다른 값**을 쓴다 — 둘의 비용을 따로
#: 보기 위해서다. 같은 값을 쓰면 어느 쪽이 얼마를 썼는지 영원히 알 수 없다.
LOOP_CREDENTIAL = "CLAUDE_CODE_OAUTH_TOKEN"

#: 고리 환경에서 **비어 있어야 하는** 변수.
#:
#: 이것이 있으면 구독 자격증명보다 우선순위가 높고, 비대화형 모드에서는 있으면 항상 그것이 쓰인다.
#: 그대로 두면 구독으로 돌 줄 알았던 고리가 종량 과금으로 돈다 — 그리고 그 사실은 청구서가 올
#: 때까지 아무 신호도 내지 않는다.
FORBIDDEN_CREDENTIAL = "ANTHROPIC_API_KEY"


def credential_problem(environment: dict[str, str]) -> str | None:
    """고리를 그 환경에서 시작해도 되는가. 문제가 없으면 `None`.

    기동 시에 본다. 돌다가 보면 이미 돈 만큼은 종량으로 청구된 뒤다.
    """
    if environment.get(FORBIDDEN_CREDENTIAL):
        return (
            f"{FORBIDDEN_CREDENTIAL}가 환경에 있다 — 이 변수는 구독 자격증명보다 우선하고 "
            f"비대화형 모드에서는 있으면 항상 쓰인다. 구독으로 돌 줄 알았던 고리가 종량 과금으로 "
            f"돌고, 그 사실은 청구서가 올 때까지 아무 신호도 내지 않는다. 비우고 다시 시작할 것."
        )
    if not environment.get(LOOP_CREDENTIAL):
        return (
            f"{LOOP_CREDENTIAL}가 비어 있다 — 고리가 쓸 자격증명이 없다. 정제 배치와 다른 값을 "
            f"넣는다(같은 값이면 둘의 비용을 가릴 수 없다)."
        )
    return None
