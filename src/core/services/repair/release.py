"""
**병합·배포·배포 후 검증과 되돌리기** — 판정만 한다.

역할/범위: 회차 기록과 배포 상태를 받아 병합해도 되는지, 다음에 무엇을 할지 정한다. 실제로
병합하고 배포하고 되돌리는 일은 `scripts/gcp_deploy.sh`와 고리가 맡는다 — 여기에는 git도
docker도 없다.

## 병합으로 가는 길을 하나만 둔다

`may_merge()` 하나만 병합을 허락한다. 길이 둘이면 한쪽에 조건을 더하는 날 다른 쪽이 그대로
남고, 그 남은 길이 가장 싼 길이 된다. 그래서 울타리(`fences`)·시험 증거(`testgen`)·기록
(`ledger`)을 **이 함수 안에서 모아** 본다.

## 되돌리는 자리는 심링크가 아니라 이미지 태그다

`scripts/gcp_deploy.sh`가 실제로 하는 일을 읽어 확인했다: 릴리스 디렉터리는 소스를 푸는 자리일
뿐이고, 돌아가는 것을 가리는 것은 **도커 이미지 태그**다. 배포는 새 리비전을 올리기 전에 지금
것을 `previous-release`로 태그하고, 기동 health가 실패하면 그 태그로 되돌려 다시 띄운다.

그래서 이 고리의 되돌리기도 같은 자리를 쓴다. 다른 자리를 만들면 배포 스크립트가 아는 되돌리기와
고리가 아는 되돌리기가 둘이 되고, 둘이 어긋난 날 어느 쪽이 돌고 있는지 아무도 모른다.

## 배포 health 통과는 검증이 아니다

배포 스크립트의 health 확인은 **컨테이너가 떴는지**만 본다. 고리의 성공 조건은
`scripts/verify_deployment.py`가 통과하는 것이다 — 그쪽은 수집 신선도, 감사 기록, 인증서 만료,
원장 중복까지 본다. 컨테이너가 멀쩡히 뜬 채로 수집이 멈춘 상태가 실제로 있었고(전례), health는
그것을 초록으로 보고한다.

## 되돌린 것도 검증해야 끝난다

되돌리고 멈추는 것으로 끝내면 돌아간 자리가 정말 돌아가는지 아무도 확인하지 않은 상태로 사람이
아침을 맞는다. 되돌리기의 검증까지 통과해야 "안전하게 멈춤"이고, 그것이 실패하면 그때는 고리가
더 할 수 있는 일이 없다 — 가장 큰 소리로 알리고 멈춘다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from src.core.services.repair import budget, diagnose, ledger, testgen

ROLLBACK_TAG = "previous-release"


def may_merge(
    run: ledger.RepairRun, observations: testgen.Observations
) -> tuple[bool, list[str]]:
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
    reasons += diagnose.cheapened_diagnosis(
        [(step.name, step.size) for step in run.steps]
    )
    return (not reasons), reasons


@dataclass(frozen=True)
class ReleaseState:
    """한 배포 시도가 지금 어디까지 왔는가."""

    #: 이번에 올린 리비전. 배포하지 않았으면 비어 있다.
    revision: str = ""
    #: 배포 스크립트의 기동 health가 통과했는가.
    healthy: bool = False
    #: `scripts/verify_deployment.py`가 통과했는가. `None`은 돌리지 않았다는 뜻이다.
    verified: bool | None = None
    #: 되돌릴 자리(`previous-release` 태그)가 그 기계에 있는가.
    rollback_available: bool = False
    #: 되돌린 뒤의 검증 결과. 되돌리지 않았으면 `None`.
    rollback_verified: bool | None = None
    #: 지금까지 시도한 횟수.
    attempts: int = 0
    #: 마지막으로 모든 검사를 통과한 커밋.
    last_accepted: str | None = None


@dataclass(frozen=True)
class Outcome:
    """다음에 무엇을 할지와 그 사유.

    `action`은 다섯 중 하나다:

    - `"verify"` — 배포는 했고 검증을 아직 돌리지 않았다.
    - `"stop"` — 검증까지 통과했다. 고리의 성공이다.
    - `"retry"` — 상한 안이고 다른 접근으로 한 번 더 돈다.
    - `"rollback"` — 상한을 다 썼다. 되돌린다.
    - `"escalate"` — 고리가 더 할 수 있는 일이 없다. 사람을 부른다.
    """

    action: str
    reason: str


def _within_budget(state: ReleaseState, because: str) -> Outcome:
    """상한을 지난 뒤에야 다시 시도한다. 상한을 다 썼으면 되돌리거나 사람을 부른다."""
    decision = budget.decide(
        budget.LoopState(
            attempts=state.attempts,
            last_accepted=state.last_accepted,
            verified=bool(state.verified),
        )
    )
    return Outcome(decision.action, f"{because} — {decision.reason}")


def next_step(state: ReleaseState) -> Outcome:
    """배포 뒤 다음 걸음.

    순서가 중요하다. **되돌리기의 검증을 가장 먼저 본다** — 되돌린 상태가 검증을 통과하지 못한
    것은 이 고리에서 가장 나쁜 상태이고, 그것이 다른 판정에 묻히면 아무도 모르게 지나간다.
    """
    if state.rollback_verified is False:
        return Outcome(
            "escalate",
            "되돌린 상태가 검증을 통과하지 못했다 — 돌아간 자리도 성한 자리가 아니다. "
            "고리가 더 할 수 있는 일이 없고, 지금 무엇이 도는지부터 사람이 확인해야 한다.",
        )
    if state.rollback_verified is True:
        return Outcome(
            "stop",
            "되돌리고 그 상태의 검증까지 통과했다 — 돌아가는 것이 마지막으로 검증된 상태다.",
        )
    # **배포하지 못한 것도 실패다.** 처음에는 이 둘을 상한 밖의 `"retry"`로 두었는데, 배포가
    # 구조적으로 실패하는 상태(인자가 빠졌다든지)에서는 그 재시도가 영원히 반복된다 — 같은
    # 고장에 모형 회차를 10분마다 다시 돌리며 사람이 쓸 한도를 태운다. "아직 안 해 봤다"가
    # 아니라 "해 봤는데 안 됐다"이므로 상한을 지난다.
    if not state.revision:
        return _within_budget(state, "배포된 리비전이 없다 — 배포 단계가 돌지 못했다")
    if not state.healthy:
        return _within_budget(
            state,
            f"{state.revision}이 기동하지 못했다 — 배포 스크립트가 "
            f"{ROLLBACK_TAG}로 이미 되돌렸다",
        )
    if state.verified is None:
        return Outcome(
            "verify",
            "컨테이너는 떴다. 그것은 검증이 아니다 — 멀쩡히 뜬 채로 수집이 멈춘 상태가 실제로 "
            "있었고 health는 그것을 초록으로 본다.",
        )
    decision = budget.decide(
        budget.LoopState(
            attempts=state.attempts,
            last_accepted=state.last_accepted,
            verified=state.verified,
        )
    )
    if decision.action != "rollback":
        return Outcome(decision.action, decision.reason)
    if not state.rollback_available:
        return Outcome(
            "escalate",
            f"상한 {budget.MAX_ATTEMPTS}회를 다 썼는데 {ROLLBACK_TAG} 태그가 그 기계에 없다 — "
            f"되돌릴 자리가 없다. 지금 도는 것은 검증을 통과하지 못한 리비전이다.",
        )
    return Outcome("rollback", decision.reason)


def rollback_commands(
    container: str, image: str, *, memory_limit: str = "1g", python: str = "python"
) -> tuple[str, ...]:
    """되돌리기 절차. 배포 스크립트가 health 실패에서 하는 것과 **같은 순서**다.

    **이 줄들은 API가 도는 기계 안에서, `~/crawling`에서 돌아야 한다.** 그 계약을 글로 적는
    이유: 한때 이 줄을 오케스트레이터에서 그대로 실행했다. 그곳에는 docker도 그 컨테이너도
    없으므로 첫 줄에서 실패하고, 그 실패는 "되돌린 자리도 검증을 통과하지 못했다"는 가장 나쁜
    보고로 바뀐다 — 안전하게 멈추는 것이 구조적으로 불가능해진다. 보내는 쪽은
    `remote_rollback`으로 감싼다.

    문장으로 두는 이유: 이 모듈은 판정만 하고 실행하지 않는다. 고리가 이 순서를 그대로 보내고,
    사람도 같은 줄을 손으로 돌릴 수 있다 — 되돌리기가 고리 안에만 있으면 고리가 죽은 날 되돌릴
    방법이 없다.

    `python`을 받는 이유: 되돌린 자리를 재는 검증이 **회차와 다른 해석기**로 돌면 저장소
    의존성이 없어 `ModuleNotFoundError`로 끝나고, 그 실패는 "되돌린 자리도 검증을 통과하지
    못했다"는 가장 나쁜 보고가 된다 — 실제로는 해석기를 잘못 고른 것뿐이다.

    `memory_limit`을 받는 이유: 배포가 세운 컨테이너에는 메모리 상한이 걸려 있다. 되돌린
    컨테이너에만 그것이 빠지면 되돌아간 자리가 배포된 자리와 다른 설정으로 돈다.
    """
    return (
        "cd ~/crawling",
        f"sudo docker tag {image}:{ROLLBACK_TAG} {image}",
        f"sudo docker rm -f {container}",
        f"sudo docker run -d --name {container} --restart unless-stopped "
        f"--log-driver journald --memory={memory_limit} --memory-swap={memory_limit} "
        f"-p 8000:8000 --env-file .env {image}",
        "curl -fsS http://localhost:8000/health",
        f"PYTHONIOENCODING=utf-8 {python} -X utf8 scripts/verify_deployment.py",
    )


def remote_rollback(vm: str, zone: str, lines: Sequence[str]) -> str:
    """`rollback_commands`를 **그 줄들이 돌아야 하는 기계로** 보내는 한 줄.

    감싸는 자리를 판정부에 두는 이유: 어느 기계에서 도는지가 되돌리기의 일부다. 보내는 쪽에
    맡기면 집행하는 곳마다 다르게 감싸고, 그중 하나는 감싸지 않는다.
    """
    script = " && ".join(lines)
    return (
        f'gcloud compute ssh --quiet {vm} --zone={zone} '
        f'--command="set -e && {script}"'
    )
