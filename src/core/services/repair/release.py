"""
**병합과 배포 후 다음 동작** — 판정만 한다.

역할/범위: 회차 기록과 배포 상태를 받아 병합해도 되는지, 다음에 무엇을 할지 정한다. 병합과
되돌리기는 `scripts/repair_round.py`가 하고 배포와 검증은 GitHub Actions가 한다 — 여기에는 git도
docker도 없다.

## 병합을 허락하는 함수를 하나만 둔다

`may_merge()` 하나만 병합을 허락한다. 둘이면 한쪽에만 조건을 더하게 되고, 나머지 한쪽이 검사를
피하는 방법이 된다. 그래서 울타리(`fences`)·시험 증거(`testgen`)·기록(`ledger`)을 **이 함수 안에서
모아** 본다.

## 되돌리기는 이미지 태그가 아니라 커밋을 되돌린다

배포의 기준은 main이다. 실행 중인 이미지 태그만 이전 것으로 바꾸면 main에는 잘못된 커밋이 그대로
남아, 다음 배포 때 그 코드가 다시 배포된다. 그래서 병합 커밋을 되돌리는 커밋을 만들어 같은
절차(CI → 병합 → 배포 → 검증)로 반영한다.

## 배포 성공은 검증이 아니다

배포 workflow는 **컨테이너가 기동했는지**까지 본다. 고리의 성공 조건은 배포 후 검증 workflow가
통과하는 것이다 — 그쪽은 수집 신선도, 감사 기록, 인증서 만료, 원장 중복까지 본다.

## 되돌린 것도 검증해야 끝난다

되돌린 상태의 검증까지 통과해야 "안전하게 멈춤"이고, 그것이 실패하면 고리가 더 할 수 있는 일이
없다 — 실패로 알리고 멈춘다.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.core.services.repair import budget, diagnose, ledger, testgen


def may_merge(run: ledger.RepairRun, observations: testgen.Observations) -> tuple[bool, list[str]]:
    """병합해도 되는가, 아니면 그 사유들. **병합을 허락하는 유일한 자리다.**

    `ledger.accepted`가 이미 울타리와 시험 통과와 기록을 보므로 여기서 다시 보지 않는다. 여기가
    더하는 것은 **네 번 돌린 결과**(`testgen`)와 **코드를 고쳤으면 시험이 따라왔는지**다 —
    원장은 "시험이 통과했다"는 한 글자만 들고 있어서, 그것이 무엇을 지키는 통과였는지는 모른다.
    """
    ok, reasons = ledger.accepted(run)
    reasons = list(reasons)
    reasons += testgen.evidence_problems(observations)
    reasons += testgen.missing_tests([change.path for change in run.changes])
    # 진단을 싼 모형으로 돌린 회차는 그 뒤 전부가 헛될 수 있으므로 결과를 믿을 근거가 없다.
    # 계획보다 큰 모형을 쓴 쪽은 막지 않는다 — 이유는 `diagnose.cheapened_diagnosis`에 있다.
    too_expensive = budget.round_too_expensive(run.total_tokens)
    if too_expensive:
        reasons.append(too_expensive)
    reasons += diagnose.cheapened_diagnosis([(step.name, step.size) for step in run.steps])
    return (not reasons), reasons


@dataclass(frozen=True)
class ReleaseState:
    """병합한 커밋이 배포되고 검증된 결과."""

    revision: str
    #: 배포 workflow가 성공했는가.
    healthy: bool
    #: 배포 후 검증 workflow가 통과했는가. `None`은 배포가 실패해 검증하지 않았다는 뜻이다.
    verified: bool | None
    #: 이 고장에 지금까지 병합한 횟수.
    attempts: int = 0
    #: 이 커밋이 앞선 수정을 되돌린 커밋인가.
    is_revert: bool = False


@dataclass(frozen=True)
class Outcome:
    """다음에 무엇을 할지와 그 사유.

    `action`은 다섯 중 하나다:

    - `"stop"` — 검증까지 통과했다. 고리의 성공이다.
    - `"retry"` — 상한 안이고 다른 접근으로 한 번 더 시도한다.
    - `"rollback"` — 상한을 다 썼다. 병합한 커밋을 되돌린다.
    - `"reverted"` — 되돌린 상태가 검증을 통과했다. 고장은 남아 있으므로 사람이 본다.
    - `"escalate"` — 고리가 더 할 수 있는 일이 없다. 사람을 부른다.
    """

    action: str
    reason: str


def next_step(state: ReleaseState) -> Outcome:
    """배포 결과를 받은 뒤의 다음 동작."""
    passed = state.healthy and state.verified is True
    if state.is_revert:
        if passed:
            return Outcome(
                "reverted",
                "병합했던 수정을 되돌렸고 되돌린 상태가 배포 후 검증을 통과했다. 원래 고장은 "
                "고쳐지지 않았다.",
            )
        return Outcome(
            "escalate",
            "되돌린 상태가 배포되지 않았거나 검증을 통과하지 못했다. 고리가 더 할 수 있는 일이 "
            "없고, 지금 실행 중인 커밋부터 사람이 확인해야 한다.",
        )
    decision = budget.decide(budget.LoopState(attempts=state.attempts, verified=passed))
    if passed:
        return Outcome(decision.action, decision.reason)
    because = (
        f"{state.revision[:12]}이 배포 후 검증을 통과하지 못했다"
        if state.healthy
        else f"{state.revision[:12]}이 배포되지 않았다"
    )
    return Outcome(decision.action, f"{because} — {decision.reason}")
