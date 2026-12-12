"""
**무엇을 읽고 고칠 것인가** — 진단과 수정의 판정부.

역할/범위: 오류의 호출 흐름에서 맥락으로 읽을 자리를 정하고, 모형이 돌 흐름을 정하고, 돌아온
변경 묶음을 받아들일지 본다. 실제로 파일을 읽고 모형을 부르는 일은 고리가 맡는다 — 여기에는
디스크도 네트워크도 없다.

## 읽지 않은 파일은 고치지 못한다

이 단계에서 모형이 스스로를 속이는 길은 시험 쪽과 다르다. 시험 쪽은 증거를 없애는 것이고, 여기는
**짐작으로 고치는 것**이다 — 오류 문구만 보고 고칠 만한 자리를 떠올려 바꾼다. 그 변경은 관련성
근거도 그럴듯하게 적히고(근거는 글이므로 쓰면 된다), 시험도 통과할 수 있다. 통과하는 이유가 고장이
나았기 때문이 아니라 고장을 건드리지 않았기 때문일 때 그렇다.

그래서 **맥락으로 읽은 자리 밖의 파일을 바꾸는 것을 거부한다.** 이것은 글이 아니라 두 목록의 비교라서
그럴듯하게 쓸 수 없다. 더 읽어야 한다면 읽은 뒤에 고치면 된다 — 막는 것은 고치는 범위가 아니라
**읽지 않고 고치는 것**이다.

## 저장소 밖 프레임은 맥락에서 뺀다

호출 흐름의 대부분은 제삼자 라이브러리와 표준 라이브러리다. 그것을 맥락에 넣으면 토큰은 쓰이고
고칠 수 있는 것은 하나도 늘지 않는다 — 저장소 밖 파일은 바꿀 수 없으므로.

그리고 저장소 안 프레임이 **하나도 없는** 신호는 이 고리가 고칠 자리가 없는 것이다. 분류가
`CODE`라 해도 그렇다 — 의존성 안에서 터진 것이고, 고치려 들면 의존성을 감싸는 엉뚱한 자리를
건드린다.

## 진단에만 큰 모형을 쓴다

진단이 틀리면 그 뒤 전부가 헛되므로 거기 쓰는 것이 싸다. 생성·정리·요약은 작은 모형이 한다.
그리고 **실제로 그렇게 돌았는지 기록으로 확인한다**(`model_plan_violations`) — 큰 모형을 전부에
쓰는 것이 가장 쉬운 길이고, 그 길은 아무 오류도 내지 않으면서 한도를 태운다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from src.core.services.repair import fences

#: 맥락으로 읽을 수 있는 자리. 저장소 안이고, 고리가 읽어서 판단에 쓸 수 있는 것들이다.
READABLE_PREFIXES = ("src/", "scripts/", "dags/", "tests/", "docs/", "deploy/")

#: 한 회차가 맥락으로 읽을 파일 수의 상한.
#:
#: 이것은 울타리가 아니라 **비용 장치**다(울타리는 `fences`가 소유한다). 호출 흐름이 깊으면
#: 프레임이 수십 개가 되고 그 전부를 읽으면 진단 한 번이 한도를 먹는다. 가까운 프레임이 고장에
#: 가깝다는 전제로 앞에서부터 자른다.
MAX_CONTEXT_FILES = 12


@dataclass(frozen=True)
class Frame:
    """호출 흐름의 한 자리."""

    #: 저장소 뿌리에서의 경로. 저장소 밖이면 절대 경로나 `site-packages` 경로가 온다.
    file: str
    line: int = 0
    function: str = ""


def in_repo(path: str) -> bool:
    """그 자리가 저장소 안에서 읽을 수 있는 자리인가."""
    normalized = path.replace("\\", "/")
    return normalized.startswith(READABLE_PREFIXES)


def nothing_writable(frames: list[Frame]) -> str | None:
    """터진 자리가 전부 **고리가 바꿀 수 없는 곳**인가. 그러면 그 사유.

    모형을 부르기 **전에** 본다. 뒤에 두면 큰 모형으로 진단까지 돌고 마지막에 울타리로 막힌다 —
    토큰은 쓰고 결과는 "막혔다"뿐이다. 그리고 그 결말이 반복되면 울타리 수만 늘어 울타리를
    조정할 근거가 흐려진다.

    가장 흔한 모양: 배선(`dags/`)이나 집행부가 예외로 죽은 신호. 저장소 안이므로
    `fix_target_missing`은 통과하지만 전부 읽기 전용이다.
    """
    inside = [frame.file for frame in frames if in_repo(frame.file)]
    if not inside:
        return None
    from src.core.services.repair import fences

    if all(fences.crossed_fences([fences.Change(path, rationale="x" * 30)]) for path in inside):
        return (
            "터진 자리가 전부 고리가 바꿀 수 없는 곳이다("
            + ", ".join(inside[:3])
            + ") — 모형을 부르기 전에 멈춘다. 여기를 고쳐야 하는 고장이라면 사람이 할 일이다."
        )
    return None


def context_plan(frames: list[Frame], extra: tuple[str, ...] = ()) -> list[str]:
    """맥락으로 읽을 자리의 목록.

    호출 흐름에 나온 순서를 지킨다 — 터진 자리에 가까운 쪽이 먼저다. `extra`는 고리가 덧붙이는
    자리(그 영역을 소유한 문서 등)이고 프레임 뒤에 붙는다.

    같은 파일이 여러 프레임에 나오면 한 번만 읽는다. 상한을 넘으면 뒤를 버린다.
    """
    planned: list[str] = []
    for path in [frame.file for frame in frames] + list(extra):
        normalized = path.replace("\\", "/")
        if not in_repo(normalized) or normalized in planned:
            continue
        planned.append(normalized)
        if len(planned) == MAX_CONTEXT_FILES:
            break
    return planned


def fix_target_missing(frames: list[Frame]) -> str | None:
    """이 고리가 고칠 자리가 호출 흐름에 **없는가**. 없으면 그 사유.

    분류가 `CODE`여도 여기서 멈춘다. 저장소 밖에서만 터진 것은 의존성 쪽이고, 그것을 "고치라"고
    넘기면 의존성을 감싸는 엉뚱한 자리를 건드린다 — 그 변경은 고장과 이어지지 않으면서 오류만
    가린다.
    """
    if not frames:
        return (
            "호출 흐름이 비어 있다 — 어디서 터졌는지 모르는 상태로는 맥락을 모을 수 없다. "
            "신호를 발행하는 자리가 흐름을 함께 담고 있는지 볼 것."
        )
    if not any(in_repo(frame.file) for frame in frames):
        return (
            "호출 흐름에 저장소 안 자리가 하나도 없다 — 의존성 안에서 터졌다. 고리가 고칠 자리가 "
            "없고, 감싸서 가리는 변경은 고장과 이어지지 않는다. 사람에게 넘긴다."
        )
    return None


#: 모형 크기. 돈이 아니라 **어디에 들어가는가**로 나눈다.
BIG = "big"
SMALL = "small"


@dataclass(frozen=True)
class PlannedStep:
    """모형이 돌 한 단계와 거기 쓸 모형 크기."""

    name: str
    size: str
    why: str


#: 한 회차의 흐름. 진단에만 큰 모형이 들어간다.
MODEL_PLAN: tuple[PlannedStep, ...] = (
    PlannedStep(
        "diagnose",
        BIG,
        "진단이 틀리면 그 뒤 전부가 헛되므로 여기 쓰는 것이 가장 싸다",
    ),
    PlannedStep("edit", SMALL, "진단이 자리를 집어 준 뒤의 생성은 작은 모형으로 된다"),
    PlannedStep("write_tests", SMALL, "시험 생성도 생성이다 — 되돌려 빨개지는지는 실행이 본다"),
    PlannedStep("summarize", SMALL, "요약은 판단이 아니다"),
)


def cheapened_diagnosis(steps: list[tuple[str, str]]) -> list[str]:
    """진단을 작은 모형으로 돌렸는가. 이것만 병합을 막는다.

    둘을 가르는 이유: 계획보다 **큰** 모형을 쓴 것은 비용만의 문제이고, 그것으로 병합을 막으면
    맞게 고친 변경을 비싸다는 이유로 버리게 된다. 반대로 진단을 싸게 돌린 것은 **그 뒤 전부가
    헛될 수 있다**는 뜻이므로 그 회차의 결과를 믿을 근거가 없다.

    그래서 큰 쪽은 기록하고 알리고(`model_plan_violations`), 싼 쪽은 막는다.
    """
    return [
        problem
        for problem in model_plan_violations(steps)
        if problem.startswith(f"{MODEL_PLAN[0].name}:")
    ]


def model_plan_violations(steps: list[tuple[str, str]]) -> list[str]:
    """실제로 돈 단계들이 계획을 지켰는가. `steps`는 (단계 이름, 모형 크기)다.

    큰 모형을 전부에 쓰는 것이 가장 쉬운 길이고, 그 길은 아무 오류도 내지 않으면서 사람이 쓸
    한도를 태운다. 그래서 기록으로 확인한다 — 기록에 남은 것과 계획을 비교하는 것은 글이 아니라
    값의 비교라서 그럴듯하게 쓸 수 없다.

    계획에 없는 단계는 판정하지 않는다(고리가 단계를 늘릴 수 있어야 한다). 다만 계획에 있는
    단계가 계획보다 **큰** 모형을 쓴 것은 잡는다.
    """
    planned = {step.name: step for step in MODEL_PLAN}
    violations = []
    for name, size in steps:
        step = planned.get(name)
        if step is None or step.size == size:
            continue
        if step.size == SMALL and size == BIG:
            violations.append(
                f"{name}: 계획은 작은 모형인데 큰 모형으로 돌았다({step.why}) — "
                f"아무 오류도 내지 않으면서 사람이 쓸 한도를 태운다."
            )
        else:
            violations.append(
                f"{name}: 계획은 큰 모형인데 작은 모형으로 돌았다({step.why}) — "
                f"진단이 틀리면 그 뒤 전부가 헛되고, 그 손실이 아낀 토큰보다 크다."
            )
    return violations


@dataclass(frozen=True)
class Proposal:
    """모형이 돌아온 결과 — 무엇을 읽고 무엇을 바꾸겠다는 것."""

    #: 실제로 읽은 자리. `context_plan`이 정해 준 것 중 읽은 것들이다.
    context_read: tuple[str, ...]
    #: 바꾸겠다는 것.
    changes: tuple[fences.Change, ...] = field(default_factory=tuple)


def unread_changes(proposal: Proposal) -> list[str]:
    """읽지 않은 파일을 바꾸려 하는가.

    **새 시험 파일만** 읽지 않아도 된다 — 없는 파일을 읽으라고 요구하면 고친 것을 지킬 시험을
    새로 쓰는 길이 막힌다.

    새 **코드** 파일은 막는다. 처음에는 새 파일 전부를 열어 뒀는데, 그러면 읽지 않고 고치는 길이
    그대로 남는다: 아무 자리에나 새 모듈을 만들어 거기에 고친 것을 적으면 읽은 파일 밖에서 코드가
    늘어난다. 이 고리가 고치는 것은 **이미 있는, 깨진 코드**이므로 새 코드 파일이 필요한 수정은
    고리의 몫이 아니다.
    """
    read = {path.replace("\\", "/") for path in proposal.context_read}
    unread = []
    for change in proposal.changes:
        path = change.path.replace("\\", "/")
        if (change.is_new and path.startswith(fences.TEST_PREFIX)) or path in read:
            continue
        unread.append(
            f"{path}: 맥락으로 읽지 않은 파일을 바꾸려 한다 — 오류 문구만 보고 고칠 자리를 "
            f"떠올린 변경은 고장을 건드리지 않고도 통과할 수 있다. 읽은 뒤에 고칠 것."
        )
    return unread


def may_proceed(proposal: Proposal) -> tuple[bool, list[str], list[str]]:
    """그 변경 묶음을 시험 단계로 넘겨도 되는가, 아니면 그 사유들.

    **울타리와 그 밖의 사유를 갈라 돌려준다**: `(넘겨도 되는가, 넘은 울타리, 그 밖의 사유)`.
    합쳐 두었더니 "읽지 않고 썼다" 같은 사유가 울타리 수에 섞였고, 그 수는 울타리를 넓힐지
    좁힐지 정하는 근거로 쓰기로 한 값이다 — 섞이면 그 근거가 흐려진다.

    둘 다 모아 돌려주는 이유(한쪽에서 멈추지 않는 이유): 하나만 알려주면 고리가 그것만 고쳐
    다시 와서 회차를 한 번 더 쓴다.
    """
    crossed = fences.crossed_fences(list(proposal.changes))
    others = unread_changes(proposal)
    if not proposal.context_read:
        others.append("맥락으로 아무것도 읽지 않았다 — 읽지 않고 쓴 변경은 짐작이다.")
    return (not crossed and not others), crossed, others
