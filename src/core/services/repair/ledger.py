"""
고리가 돈 한 회차에 **무엇이 있었는가** — 판정만 한다.

역할/범위: 회차 기록을 모아 빠진 것이 없는지 보고, 감사 원장에 적을 모양으로 바꾼다. 실제로
적는 일은 `src/infra/repositories/audit_repository.py`가 맡는다.

## 빠진 기록을 통과시키지 않는 이유

기록은 **없어도 아무것도 실패하지 않는다.** 고리는 그대로 돌고 시험은 통과하고 배포도 된다 —
빠진 것은 나중에 "그때 왜 그렇게 고쳤지"를 물을 때 드러나고, 그때는 되짚을 방법이 없다.

그래서 기록이 모자란 회차는 **성공으로 받아들이지 않는다.** 기록을 남기는 일이 선택이면 바쁜
회차에서 가장 먼저 빠지는 것이 그것이다.

## 비용을 토큰 수로 남기는 이유

자격증명마다 과금 체계가 다르다(구독과 종량). 돈으로만 적으면 두 자격증명의 회차를 비교할 수
없다 — 토큰 수는 체계와 무관하게 같은 단위다. 돈은 거기서 계산하면 된다.

## 사람 기록과 섞지 않는다

고리의 회차는 `AuditKind.REPAIR`로, `actor`에 고리의 이름을 적는다. 사람이 한 일과 기계가 스스로
한 일을 가릴 수 있어야 하고, **둘 다 같은 `trace_id`로 좇을 수 있어야 한다** — 분리가 단절이
되면 "이 배포는 사람이 한 것인가 고리가 한 것인가"에 답할 수 없다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: 이 고리가 감사 원장에 자기를 적는 이름. 사람 기록과 가리는 유일한 수단이다.
ACTOR = "auto-repair-loop"


@dataclass(frozen=True)
class ModelStep:
    """모형이 돈 한 단계. 어떤 모형이 무엇을 했고 얼마를 썼는가.

    `model`과 `size`를 따로 두는 이유: **이름과 크기는 다른 사실이다.** 한때 한 칸에 둘을
    섞었는데, 기록에는 모형 이름이 들어가고 계획 비교는 크기를 보므로 비교가 늘 어긋났다 —
    계획을 지킨 회차가 매번 위반으로 잡혔고, 그 거짓 경보는 아무 결과도 없어서 드러나지 않았다.
    """

    name: str
    #: 실제로 쓴 모형의 이름(`claude-opus-5-5` 등). 기록에 남는 값이다.
    model: str
    input_tokens: int
    output_tokens: int
    #: 그 단계가 쓴 모형의 **크기**(`diagnose.BIG`/`SMALL`). 계획과 대조하는 값이다.
    size: str = ""

    @property
    def tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True)
class ChangeRecord:
    """바꾼 파일 하나 — 무엇을 바꿨고 고친 오류와 어떻게 이어지는지."""

    path: str
    #: 그 파일의 차이. 본문 전체가 아니라 바뀐 줄만이다.
    diff: str
    rationale: str


@dataclass(frozen=True)
class RepairRun:
    """고리가 돈 한 회차의 전부.

    기본값을 두지 않는 자리가 많은 이유: 기본값은 "적지 않아도 통과하는 길"이고, 기록에서 그
    길이 열려 있으면 바쁜 회차가 그 길로 간다.
    """

    #: 사건을 기계 경계 넘어 엮는 글자. 사람 기록과 같은 자리를 쓴다.
    trace_id: str
    #: 어떤 오류 신호로 깨어났는지 — 신호의 종류와 그 `code`.
    trigger: str
    #: 규칙이 내린 분류.
    rule_verdict: str
    #: 모형이 내린 분류.
    model_verdict: str
    #: 모은 맥락 — 읽은 파일·문서의 경로 목록. 내용은 담지 않는다(본문은 원장에 넣지 않는다).
    context_read: tuple[str, ...]
    #: 모형이 돈 흐름.
    steps: tuple[ModelStep, ...]
    #: 바꾼 것.
    changes: tuple[ChangeRecord, ...]
    #: 시험이 통과했는가.
    tests_passed: bool
    #: 고친 코드를 되돌렸을 때 새 시험이 **빨개졌는가**. `None`은 확인하지 않았다는 뜻이고,
    #: 그 상태는 통과로 세지 않는다.
    revert_went_red: bool | None
    #: 배포했는가, 배포 뒤 검증이 통과했는가.
    deployed: bool = False
    verified: bool = False
    #: 되돌렸다면 그 사유.
    rolled_back_because: str = ""
    #: 넘은 울타리. 비어 있지 않으면 그 회차는 받아들여지지 않는다.
    crossed_fences: tuple[str, ...] = field(default_factory=tuple)

    @property
    def verdicts_disagree(self) -> bool:
        """규칙과 모형이 다른 말을 했는가. 불일치 **자체가 남아야 하는 사실**이다 — 어느 쪽이
        맞았는지는 나중에 알게 되고, 그때 이 기록이 없으면 비교할 것이 없다."""
        return self.rule_verdict != self.model_verdict

    @property
    def total_tokens(self) -> int:
        return sum(step.tokens for step in self.steps)


#: 기록이 모자란 회차를 가리는 자리. 하나라도 비면 그 회차는 성공이 아니다.
def missing_records(run: RepairRun) -> list[str]:
    """회차 기록에서 빠진 것. 비어 있으면 되짚을 수 있는 기록이다."""
    missing: list[str] = []
    if not run.trace_id:
        missing.append("추적 식별자가 없다 — 사람 기록과 엮을 수 없고, 이 회차는 어디에도 닿지 않는다")
    if not run.trigger:
        missing.append("무엇으로 깨어났는지가 없다")
    if not run.rule_verdict or not run.model_verdict:
        missing.append("규칙과 모형의 분류 둘 다 있어야 한다 — 하나만으로는 불일치를 볼 수 없다")
    if not run.context_read:
        missing.append("무엇을 읽고 판단했는지가 없다")
    if not run.steps:
        missing.append("모형이 어떤 흐름으로 돌았는지가 없다")
    if run.total_tokens <= 0:
        missing.append("쓴 토큰이 0이다 — 비용을 비교할 수 없다")
    if not run.changes:
        missing.append("무엇을 바꿨는지가 없다")
    for change in run.changes:
        if not change.rationale.strip():
            missing.append(f"{change.path}: 고친 오류와 어떻게 이어지는지가 없다")
    return missing


def accepted(run: RepairRun) -> tuple[bool, list[str]]:
    """그 회차를 성공으로 받아들이는가, 아니면 그 이유들.

    받아들이는 조건 넷: 울타리를 넘지 않았고, 시험이 통과했고, **되돌렸을 때 새 시험이 빨개졌고**,
    기록이 모자라지 않다.

    되돌려 빨개지는지를 조건에 둔 이유: 빨개지지 않는 시험은 아무것도 지키지 않으면서 통과만
    만든다. 조사한 사례에서 생성된 시험을 모형 판정자에게만 맡기면 결함 있는 시험을 승인했다 —
    실제로 돌려 보는 것이 그 자리를 메운다.
    """
    reasons: list[str] = []
    if run.crossed_fences:
        reasons += [f"울타리를 넘었다: {fence}" for fence in run.crossed_fences]
    if not run.tests_passed:
        reasons.append("시험이 통과하지 않았다")
    if run.revert_went_red is None:
        reasons.append(
            "되돌려 빨개지는지 확인하지 않았다 — 확인하지 않은 시험은 통과로 세지 않는다"
        )
    elif not run.revert_went_red:
        reasons.append(
            "고친 코드를 되돌려도 시험이 통과했다 — 그 시험은 아무것도 지키지 않는다"
        )
    reasons += missing_records(run)
    return (not reasons), reasons


def as_audit_detail(run: RepairRun) -> dict[str, object]:
    """감사 원장의 `detail`에 넣을 모양.

    `diff`를 담지 않는다 — 원장은 본문을 담지 않는 자리이고(사람이 쓴 글이 섞이면 보존 기간 동안
    지우기 어려운 자리가 된다), 바뀐 내용 자체는 커밋이 들고 있다. 여기 남기는 것은 **어느 파일이
    왜 바뀌었는가**다. 그것이 커밋과 이 기록을 잇는 열쇠다.
    """
    ok, reasons = accepted(run)
    return {
        "trigger": run.trigger,
        "rule_verdict": run.rule_verdict,
        "model_verdict": run.model_verdict,
        "verdicts_disagree": run.verdicts_disagree,
        "context_read": list(run.context_read),
        "steps": [
            {
                "name": step.name,
                "model": step.model,
                "size": step.size,
                "input_tokens": step.input_tokens,
                "output_tokens": step.output_tokens,
            }
            for step in run.steps
        ],
        "total_tokens": run.total_tokens,
        "changed": [
            {"path": change.path, "rationale": change.rationale} for change in run.changes
        ],
        "tests_passed": run.tests_passed,
        "revert_went_red": run.revert_went_red,
        "deployed": run.deployed,
        "verified": run.verified,
        "rolled_back_because": run.rolled_back_because,
        "crossed_fences": list(run.crossed_fences),
        "accepted": ok,
        "not_accepted_because": reasons,
    }
