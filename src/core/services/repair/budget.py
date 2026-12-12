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


#: 한 회차가 쓸 수 있는 토큰 총량(들인 것 + 낸 것).
#:
#: 숫자의 근거는 아직 측정이 아니다 — 한 회차를 실제로 돌려 보기 전에는 모른다. 그래도 값이
#: **있어야** 하는 이유: 상한이 없으면 한 회차가 맥락을 키우며 구독 한도를 통째로 먹을 수 있고,
#: 그 일은 한 번으로 끝나지 않는다(다음 회차가 같은 자리에서 같은 일을 한다). 넉넉하게 두고
#: 측정한 뒤 좁힌다 — 좁히는 것은 값을 바꾸는 일이지만, 없던 상한을 만드는 것은 설계를 바꾸는
#: 일이다.
MAX_ROUND_TOKENS = 400_000


def round_too_expensive(total_tokens: int) -> str | None:
    """이 회차가 한 회차 몫을 넘겼는가. 넘기지 않았으면 `None`.

    넘긴 회차를 **받아들이지 않는** 이유: 넘겼다는 것은 맥락이 계획보다 커졌다는 뜻이고, 그
    회차의 판단은 계획한 모양으로 내려지지 않았다. 토큰을 아끼려는 것이 아니라 계획 밖에서
    내려진 판단을 믿지 않으려는 것이다.
    """
    if total_tokens > MAX_ROUND_TOKENS:
        return (
            f"한 회차가 {total_tokens:,} 토큰을 썼다 — 한 회차 몫 {MAX_ROUND_TOKENS:,}을 넘겼다. "
            f"맥락이 계획보다 커졌다는 뜻이고, 그 판단은 계획한 모양으로 내려지지 않았다."
        )
    return None


#: 한도가 다 됐다는 말에 들어 있는 조각. 모형을 부르는 길이 돌려준 **글자**로 가린다.
#:
#: 남은 한도를 수로 읽어 바닥과 견주는 모양을 쓰지 않는 이유: 구독 한도의 남은 양을 알려주는
#: 길이 없다. 읽을 수 없는 값을 바닥과 견주는 코드는 늘 "읽지 못했다"로 떨어지고, 그러면 고리는
#: 한 회차도 돌지 못한다 — 켜 둔 적 없는 장치가 켜져 있는 척하는 상태다.
#:
#: 그래서 **실제로 관측되는 신호**로 가린다: 부른 쪽이 한도 때문에 거절당했다는 말. 그때
#: 미루고 알린다(설계 §4.1이 약속한 동작은 그것이다).
QUOTA_MARKERS: tuple[str, ...] = (
    "usage limit",
    "rate limit",
    "quota",
    "limit reached",
    "한도",
)


def quota_exhausted(output: str) -> bool:
    """모형을 부르다 **한도 때문에** 거절당했는가.

    거절을 고장과 가르는 이유: 한도는 코드를 고쳐서 낫지 않는다. 가리지 않으면 고리는 한도에
    막힌 회차를 "고칠 수 없는 고장"으로 세고, 그 수가 상한을 먹어 고칠 수 있는 고장이 올 때
    남은 시도가 없다.
    """
    low = output.lower()
    return any(marker in low or marker in output for marker in QUOTA_MARKERS)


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
