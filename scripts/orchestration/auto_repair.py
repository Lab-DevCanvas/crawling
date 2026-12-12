"""
자동 수정 고리를 **부르는** 자리 — 명령을 만들어 돌리고 그 JSON을 읽는다.

역할/범위: 판정도 집행도 하지 않는다. 회차의 일은 이 저장소의 환경에서 도는
`scripts/repair_round.py`가 하고, 여기는 그 명령을 만들고 결과를 읽을 뿐이다. 배선은
`dags/auto_repair.py`, 값은 `dags/_config.py`가 소유한다.

## 왜 여기서 판정하지 않는가

이 폴더는 **표준 라이브러리만** 쓴다. 오케스트레이터 환경은 이 저장소의 의존성을 공유하지 않으므로
`src.*`를 불러오면 DAG가 뜨지 않고, 그 실패는 작업이 처음 도는 순간에야 드러난다
(`tests/unit/test_dag_thinness.py`가 막는다).

그래서 판정을 여기 **다시 적지 않는다.** 적으면 저장소 안의 판정과 두 벌이 되고, 한쪽만 고쳐지는
날 울타리가 둘로 갈린다 — 그것이 울타리를 없애는 가장 조용한 길이다. 되돌리기 절차까지 회차
쪽에서 값으로 받아 오는 이유가 그것이다.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass

NEWLINE = chr(10)

#: 회차를 돌리는 진입점. 글자로 두 번 적지 않는다 — 옮겨지는 날 한쪽만 고쳐지면 DAG가 없는
#: 파일을 부르고, 그 실패는 "고리가 조용히 돌지 않는 것"으로 보인다.
ENTRYPOINT = "scripts/repair_round.py"


def round_command(
    stage: str,
    *,
    input_path: str,
    workspace: str,
    big_model: str = "",
    small_model: str = "",
    model_timeout: int = 0,
    scripted: str = "",
) -> tuple[str, ...]:
    """회차 명령 한 줄. `scripted`를 주면 모형 없이 흐름만 돌린다."""
    command = [
        "python",
        "-X",
        "utf8",
        ENTRYPOINT,
        stage,
        "--input",
        input_path,
        "--workspace",
        workspace,
    ]
    if big_model:
        command += ["--big-model", big_model]
    if small_model:
        command += ["--small-model", small_model]
    if model_timeout:
        command += ["--model-timeout", str(model_timeout)]
    if scripted:
        command += ["--scripted", scripted]
    return tuple(command)


@dataclass(frozen=True)
class Result:
    """회차가 돌려준 것."""

    action: str
    payload: dict[str, object]
    output: str

    @property
    def reason(self) -> str:
        reasons = self.payload.get("reasons")
        if isinstance(reasons, list) and reasons:
            return NEWLINE.join(str(line) for line in reasons)
        return str(self.payload.get("reason", ""))


def read_result(ok: bool, output: str) -> Result:
    """회차의 출력에서 판정을 읽는다.

    JSON이 아니면 **`"crashed"`로 돌려준다.** 빈 결과로 이어가면 그 회차가 "아무 일도 없었다"로
    기록되고, 모형이 돌다 죽은 것과 처리할 이벤트가 없던 것이 같은 모양으로 남는다.
    """
    for line in reversed(output.splitlines()):
        stripped = line.strip()
        if not stripped.startswith("{"):
            continue
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict) and "action" in payload:
            return Result(str(payload["action"]), payload, output)
    return Result(
        "crashed",
        {"reason": f"회차가 판정을 내놓지 않았다(종료 {'정상' if ok else '실패'})"},
        output,
    )


def run_round(
    runner, command: Sequence[str]
) -> Result:  # noqa: ANN001 — 돌리는 쪽을 주입받는다
    """명령을 돌리고 결과를 읽는다. `runner`는 (명령) → (통과했는가, 출력)이다."""
    ok, output = runner(list(command))
    return read_result(ok, output)


def shell_runner(cwd: str, timeout: int = 3600):
    """실제로 명령을 돌리는 `runner`. 이 폴더가 subprocess 밖의 것을 쓰지 않는 이유는 머리말에 있다."""

    def run(command: Sequence[str]) -> tuple[bool, str]:
        completed = subprocess.run(
            list(command),
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return completed.returncode == 0, (completed.stdout or "") + (
            completed.stderr or ""
        )

    return run


def write_input(path: str, payload: dict[str, object]) -> str:
    """회차에 넘길 값을 파일로 적는다.

    명령줄 인자로 넘기지 않는 이유: 이벤트에는 역추적과 메시지가 들어 있어 길고, 길이 상한에
    걸리면 **잘린 이벤트로 회차가 돈다.** 잘린 자리는 오류를 내지 않고 맥락만 줄어든다.
    """
    import pathlib

    target = pathlib.Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return str(target)


@dataclass(frozen=True)
class Launch:
    """회차를 부르는 데 필요한 값 전부. `dags/_config.py`가 읽은 것을 그대로 받는다."""

    workspace: str
    event_ledger: str
    event_marker: str
    big_model: str
    small_model: str
    model_timeout: int
    image: str
    container: str
    round_input: str
    settle_input: str


@dataclass(frozen=True)
class Step:
    """한 작업이 남긴 것 — 다음 작업에 넘길 상태와 **무엇을 알릴지**.

    알림 여부를 값으로 돌려주는 이유: 배선(`dags/`)에 분기가 쌓이는 것을 막는 규칙이 있고
    (`tests/unit/test_dag_thinness.py`), 알릴지 말지는 분기다. 여기서 정해 값으로 넘기면 배선은
    `announce(...)` 한 줄이 된다.
    """

    state: dict[str, object]
    title: str = ""
    message: str = ""
    #: `"success"`, `"warning"`, `"failure"` 중 하나 — `Severity`와 같은 글자를 쓴다. 다른
    #: 글자를 쓰면 옮기는 자리가 또 하나 생기고, 그 자리가 틀리면 색이 뜻을 잃는다.
    #: `"failure"`는 알리고 **작업을 실패시킨다.**
    level: str = "success"


def next_event(launch: Launch) -> Step:
    """발행된 이벤트 하나. 읽은 자리를 **먼저** 옮긴다 — 이유는 `repair_events.mark_read`에 있다."""
    import pathlib

    from scripts.orchestration import repair_events

    ledger = pathlib.Path(launch.event_ledger)
    marker = pathlib.Path(launch.event_marker)
    events = repair_events.unread(ledger, marker)
    repair_events.mark_read(ledger, marker)
    if not events:
        return Step({"idle": True})
    return Step({"idle": False, "event": events[0], "waiting": len(events) - 1})


def attempt_round(launch: Launch, state: dict[str, object], trace_id: str) -> Step:
    """회차를 돌리고 그 결과를 상태와 알림으로 바꾼다.

    `"refused"`를 실패로 만들지 않는 이유: 손대지 않기로 한 것은 고장이 아니다. 빨간불로 바꾸면
    사람이 고칠 것이 없는 회차를 날마다 들여다보게 되고, 그러면 빨간불이 뜻을 잃는다.
    """
    if state.get("idle"):
        return Step({"idle": True})
    event = dict(state.get("event") or {})  # type: ignore[arg-type]
    result = run_round(
        shell_runner(launch.workspace),
        round_command(
            "round",
            input_path=write_input(launch.round_input, {**event, "trace_id": trace_id}),
            workspace=launch.workspace,
            big_model=launch.big_model,
            small_model=launch.small_model,
            model_timeout=launch.model_timeout,
        ),
    )
    if result.action == "refused":
        return Step(
            {"idle": True},
            "자동 수정 고리가 손대지 않기로 했다",
            result.reason,
            "success",
        )
    if result.action != "ready":
        return Step(
            {"idle": True},
            f"자동 수정 고리가 멈췄다: {result.action}",
            result.reason or result.output[-1500:],
            "failure",
        )
    return Step(
        {
            "idle": False,
            "trace_id": trace_id,
            "detail": result.payload.get("detail"),
            "plan_violations": result.payload.get("plan_violations"),
        }
    )


def deploy_and_verify(launch: Launch, state: dict[str, object]) -> Step:
    """배포하고 **검증한다** — 한 걸음이다.

    나누면 검증이 건너뛰어지는 경로(앞이 예외로 죽는 길)가 생기고, 그 경로로 끝난 회차는
    **검증되지 않은 리비전이 도는 상태**인데 화면에서는 실패로만 보인다.
    """
    if state.get("idle"):
        return Step(dict(state))
    run = shell_runner(launch.workspace)
    healthy, log = run(["bash", "scripts/gcp_deploy.sh"])
    verified: bool | None = None
    if healthy:
        verified, verify_log = run(["python", "-X", "utf8", "scripts/verify_deployment.py"])
        log += NEWLINE + verify_log
    return Step({**state, "healthy": healthy, "verified": verified, "log": log[-2000:]})


def settle(launch: Launch, state: dict[str, object]) -> Step:
    """다음 걸음을 회차 쪽에 묻고, 되돌려야 하면 되돌린 뒤 **그 상태까지 다시 묻는다.**

    되돌리기 절차도 회차가 값으로 준다 — 이 폴더는 판정부를 불러올 수 없으므로 여기 적으면
    배포가 아는 되돌리기와 고리가 아는 되돌리기가 둘이 된다.
    """
    if state.get("idle"):
        return Step({"idle": True})
    run = shell_runner(launch.workspace)
    asked: dict[str, object] = {
        "revision": state.get("trace_id", ""),
        "healthy": state.get("healthy"),
        "verified": state.get("verified"),
        "attempts": 1,
        "container": launch.container,
        "image": launch.image,
    }
    result = _ask_settle(launch, run, asked)
    if result.action == "rollback":
        rolled, transcript = _roll_back(run, result)
        result = _ask_settle(launch, run, {**asked, "rollback_verified": rolled})
        result = Result(result.action, result.payload, transcript)
    return Step(
        {"idle": False, "action": result.action},
        f"자동 수정 고리 회차: {result.action}",
        NEWLINE.join([result.reason, f"추적: {state.get('trace_id', '')}"]),
        "success"
        if result.action == "stop"
        else ("failure" if result.action in ("escalate", "crashed") else "warning"),
    )


def _ask_settle(launch: Launch, run, asked: dict[str, object]) -> Result:  # noqa: ANN001
    return run_round(
        run,
        round_command(
            "settle",
            input_path=write_input(launch.settle_input, asked),
            workspace=launch.workspace,
        ),
    )


def _roll_back(run, result: Result) -> tuple[bool, str]:  # noqa: ANN001
    """되돌린다. 한 줄이라도 실패하면 **거기서 멈춘다** — 이어서 돌리면 절반 되돌아간 상태가 남고,
    그 상태는 무엇이 도는지 말해 주지 않는다."""
    commands = result.payload.get("rollback_commands") or []
    transcript = []
    for line in commands:  # type: ignore[union-attr]
        ok, output = run(["bash", "-lc", str(line)])
        transcript.append(f"$ {line}{NEWLINE}{output[-600:]}")
        if not ok:
            return False, NEWLINE.join(transcript)
    return True, NEWLINE.join(transcript)


def announce(target, logger, step: Step) -> dict[str, object]:  # noqa: ANN001
    """`Step`이 정한 알림을 보낸다. `"failure"`면 보내고 나서 작업을 실패시킨다.

    순서(보내고 나서 올리기)는 `fail_with_alert`가 소유한다 — 여기서 다시 적지 않는다.
    """
    from scripts.orchestration.notifications import (
        Severity,
        fail_with_alert,
        notify,
    )

    if not step.title:
        return step.state
    if step.level == "failure":
        fail_with_alert(target, step.title, step.message, logger)
    notify(
        target,
        step.title,
        [step.message],
        Severity(step.level),
    )
    return step.state
