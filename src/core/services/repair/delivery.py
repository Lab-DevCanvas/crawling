"""
병합한 커밋이 **배포되고 검증됐는지**를 GitHub Actions의 실행 기록으로 판정한다.

역할/범위: CI·배포·배포 후 검증의 실행 목록을 받아 지금 상태를 돌려준다. 목록을 조회하는 일은
`scripts/repair_round.py`가 한다.

## 실행을 커밋이 아니라 시각으로 잇는 이유

배포와 검증은 `workflow_run`으로 시작한다. 그런 실행의 `headSha`는 앞 실행의 커밋이 아니라
**시작한 순간의 main 최신 커밋**이다. 그 사이 다른 커밋이 main에 들어오면 값이 달라지므로
커밋으로 찾으면 실제로 있는 실행을 찾지 못한다. 그래서 커밋으로 찾는 것은 CI뿐이고, 배포는 CI가
끝난 뒤 처음 시작한 실행, 검증은 배포가 끝난 뒤 처음 시작한 실행으로 정한다.

취소되거나 건너뛴 실행은 제외한다. 같은 동시 실행 묶음에서 대기하던 실행은 더 새로운 실행이
들어오면 취소되고, 새 실행이 이 커밋을 포함해 배포한다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

#: 병합 뒤 이 시간이 지나도 검증 결과가 없으면 더 기다리지 않는다. 오케스트레이터 배포는 실행 중인
#: 회차가 끝나기를 최대 40분 기다리므로 그 시간과 CI·배포·검증 시간을 합친 값보다 길게 둔다.
DEADLINE = timedelta(hours=2)

#: 앞 실행의 종료 시각과 다음 실행의 시작 시각이 초 단위로 기록되며 생기는 오차.
_CLOCK_TOLERANCE = timedelta(seconds=5)

#: 결과로 세지 않는 결론.
_REPLACED = frozenset({"cancelled", "skipped"})


@dataclass(frozen=True)
class WorkflowRun:
    """GitHub Actions 실행 하나. `gh run list --json`의 값을 그대로 옮긴다."""

    head_sha: str
    status: str
    conclusion: str
    created_at: datetime
    updated_at: datetime
    url: str = ""

    @property
    def finished(self) -> bool:
        return self.status == "completed"

    @property
    def passed(self) -> bool:
        return self.conclusion == "success"


@dataclass(frozen=True)
class Delivery:
    """병합한 커밋의 현재 상태."""

    #: 결과를 더 기다려야 하면 `True`. 이때 `healthy`·`verified`는 뜻이 없다.
    pending: bool
    healthy: bool = False
    #: 배포가 실패해 검증하지 않았으면 `None`.
    verified: bool | None = None
    #: 판정의 근거로 본 실행들.
    evidence: tuple[str, ...] = ()


def _first_after(runs: Sequence[WorkflowRun], moment: datetime) -> WorkflowRun | None:
    later = [
        run
        for run in runs
        if run.created_at >= moment - _CLOCK_TOLERANCE and run.conclusion not in _REPLACED
    ]
    return min(later, key=lambda run: run.created_at, default=None)


def judge(
    commit: str,
    *,
    ci: Sequence[WorkflowRun],
    deploys: Sequence[WorkflowRun],
    verifications: Sequence[WorkflowRun],
) -> Delivery:
    """CI → 배포 → 검증 순서로 보고, 실패했거나 아직 끝나지 않은 첫 단계에서 멈춘다."""
    own = next((run for run in ci if run.head_sha == commit), None)
    if own is None:
        return Delivery(pending=True, evidence=(f"main CI: {commit[:12]}의 실행이 아직 없다",))
    evidence: tuple[str, ...] = ()
    # 첫 단계는 시각이 정확하므로 아래에서 빼는 오차만큼 미리 더해 둔다.
    moment = own.created_at + _CLOCK_TOLERANCE
    for name, runs in (("main CI", ci), ("배포", deploys), ("배포 후 검증", verifications)):
        run = _first_after(runs, moment)
        if run is None:
            return Delivery(pending=True, evidence=(*evidence, f"{name}: 실행이 아직 없다"))
        if not run.finished:
            return Delivery(pending=True, evidence=(*evidence, f"{name}: 진행 중 — {run.url}"))
        evidence = (*evidence, f"{name}: {run.conclusion} — {run.url}")
        if not run.passed:
            is_verification = runs is verifications
            return Delivery(
                pending=False,
                healthy=is_verification,
                verified=False if is_verification else None,
                evidence=evidence,
            )
        moment = run.updated_at
    return Delivery(pending=False, healthy=True, verified=True, evidence=evidence)


def overdue(merged_at: datetime, now: datetime) -> bool:
    """병합 뒤 결과를 기다릴 수 있는 시간을 넘겼는가."""
    return now - merged_at > DEADLINE
