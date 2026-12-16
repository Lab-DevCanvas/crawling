"""
자동 수정 고리를 **부르는** 쪽 — 명령을 만들어 실행하고 그 JSON을 읽는다.

역할/범위: 고치고 병합하는 일은 수집 서버의 고리 이미지 안에서 실행되는
`scripts/repair_round.py`가 하고, 배포와 검증은 GitHub Actions가 한다. 여기는 그 명령을 만들고,
회차 사이에 남겨야 하는 것(병합 기록, 시도 수)을 파일로 보관하고, 무엇을 알릴지 정한다. 배선은
`dags/auto_repair.py`, 값은 `dags/_config.py`가 소유한다.

## 왜 여기서 판정하지 않는가

이 폴더는 **표준 라이브러리만** 쓴다. 오케스트레이터 환경은 이 저장소의 의존성을 공유하지 않으므로
`src.*`를 불러오면 DAG가 올라오지 않는다(`tests/unit/test_dag_thinness.py`가 막는다). 판정을 여기
다시 적으면 저장소 안의 판정과 두 벌이 되어 한쪽만 고쳐질 수 있다.

## 배포 결과를 같은 회차에서 기다리지 않는 이유

오케스트레이터 코드가 바뀐 배포는 **실행 중인 DAG 회차가 끝나기를 기다린다**
(`scripts/gcp_deploy_airflow.sh`). 고리가 병합한 뒤 같은 회차에서 배포를 기다리면 둘이 서로를
기다리다 시간 초과로 실패한다. 그래서 병합한 회차는 기록만 남기고 끝내고, 다음 회차부터 결과를
확인한다. 결과가 정해질 때까지 새 이벤트는 처리하지 않는다.
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import pathlib
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast

from scripts.orchestration import repair_events, repair_report
from scripts.orchestration.remote import RemoteHost, wherever

NEWLINE = chr(10)

#: 회차를 실행하는 진입점.
ENTRYPOINT = "scripts/repair_round.py"

#: 컨테이너 안에서 작업 복사본과 입력이 보이는 경로.
WORKSPACE_INSIDE = "/workspace"
IO_INSIDE = "/io"

#: 고리 컨테이너의 이름. 이름을 고정하면 앞 회차의 컨테이너가 남아 있을 때 새 컨테이너가 시작되지
#: 않으므로, 두 회차가 같은 작업 복사본을 동시에 고치지 못한다.
CONTAINER_NAME = "taco-repair-round"

#: 컨테이너가 작업 제한 시간보다 먼저 스스로 끝나는 여유(초). 작업이 먼저 끊기면 원격 컨테이너는
#: 계속 실행되고 결과도 받지 못한다.
TIME_LIMIT_MARGIN_SECONDS = 300

#: 컨테이너 안의 git 설정. 토큰은 값으로 적지 않고 `gh`가 환경의 `GH_TOKEN`을 읽어 git에 준다.
GIT_SETTINGS: tuple[tuple[str, str], ...] = (
    ("credential.https://github.com.helper", "!gh auth git-credential"),
    ("user.name", "taco-repair-loop"),
    ("user.email", "taco-repair-loop@users.noreply.github.com"),
)


@dataclass(frozen=True)
class Launch:
    """고리를 실행하는 데 필요한 값 전부. `dags/_config.py`가 읽은 것을 그대로 받는다.

    **기본값을 두지 않는다.** 배선이 값을 빠뜨리면 DAG를 불러올 때 실패해야 한다. 기본값이 있으면
    빠뜨린 채로 올라가고, 고리는 이벤트를 받은 뒤에야 시작하지 못한다.
    """

    event_ledger: str
    event_marker: str
    #: 고장마다 병합한 커밋의 목록. 개수가 시도 수이고, 되돌릴 때 이 커밋들을 되돌린다.
    attempt_file: str
    #: 같은 고장을 몇 번 다시 깨웠는지. 미룬 회차는 시도에 세지 않으므로 따로 센다.
    republish_file: str
    #: 병합했지만 배포·검증 결과를 아직 확인하지 못한 커밋 하나.
    delivery_file: str
    big_model: str
    small_model: str
    model_timeout: int
    #: 한 작업의 제한 시간(초).
    task_timeout: int
    #: 고리가 실행되는 기계.
    vm: str
    zone: str
    project: str
    #: 그 기계에 있는 작업 복사본, 입력 폴더, 자격증명 파일.
    workspace: str
    io_dir: str
    env_file: str
    loop_image: str
    #: 컨테이너의 사용자. 작업 복사본의 소유자와 같아야 git이 거절하지 않는다.
    run_as: str
    memory_limit: str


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


def runner_for(launch: Launch):
    """고리가 실행되는 기계의 **호스트에서** 명령을 실행하는 `runner`."""
    host = RemoteHost(project=launch.project, zone=launch.zone, name=launch.vm)

    def run(command: Sequence[str]) -> tuple[bool, str]:
        return _execute(wherever(host, [str(part) for part in command]), launch.task_timeout)

    return run


def in_container(launch: Launch, arguments: Sequence[str]) -> list[str]:
    """명령을 **고리 이미지 안에서** 실행하는 `docker run`.

    호스트에서 실행하지 않는 이유: 호스트의 파이썬은 이 저장소의 문법을 읽지 못하고 의존성도
    없다.

    메모리 상한과 `--oom-score-adj`를 주는 이유: 같은 기계에서 사용자 API가 실행된다. 메모리가
    모자라면 고리가 먼저 종료되어야 한다.
    """
    git = ["-e", f"GIT_CONFIG_COUNT={len(GIT_SETTINGS)}"]
    for index, (key, value) in enumerate(GIT_SETTINGS):
        git += ["-e", f"GIT_CONFIG_KEY_{index}={key}", "-e", f"GIT_CONFIG_VALUE_{index}={value}"]
    time_limit = max(launch.task_timeout - TIME_LIMIT_MARGIN_SECONDS, 60)
    return [
        "sudo",
        "docker",
        "run",
        "--rm",
        "--name",
        CONTAINER_NAME,
        "--user",
        launch.run_as,
        f"--memory={launch.memory_limit}",
        f"--memory-swap={launch.memory_limit}",
        "--oom-score-adj=500",
        # 이 사용자의 집이 이미지에 없다.
        "-e",
        "HOME=/tmp",
        *git,
        # 자격증명은 파일로 넣는다. 명령줄에 적으면 프로세스 목록과 작업 로그에 남는다.
        "--env-file",
        launch.env_file,
        "-v",
        f"{launch.workspace}:{WORKSPACE_INSIDE}",
        "-v",
        f"{launch.io_dir}:{IO_INSIDE}:ro",
        "-w",
        WORKSPACE_INSIDE,
        "--entrypoint",
        "timeout",
        launch.loop_image,
        str(time_limit),
        *arguments,
    ]


def put_file(run, path: str, payload: dict[str, object]) -> str:  # noqa: ANN001
    """회차에 넘길 값을 **일이 도는 기계의 호스트에** 적는다. 적힌 경로를 돌려준다.

    오케스트레이터에 적으면 원격에서 도는 회차가 그 파일을 읽지 못한다 — 그 실패는
    "입력이 없다"가 아니라 회차가 죽은 모양으로 나타난다.

    base64로 싣는 이유: 오류 본문에는 어떤 글자든 올 수 있고, 원격 울타리는 그중 여럿을
    거절한다. 글자를 가리지 않는 모양으로 바꿔 보내면 그 거절이 회차를 죽이지 않는다.
    """
    encoded = base64.b64encode(json.dumps(payload, ensure_ascii=False).encode("utf-8")).decode(
        "ascii"
    )
    # 두 번에 나누고 `;` 없이 적는 이유: 원격 울타리가 `;`도 거절한다. 한 줄에 두 문장을
    # 넣으려면 `;`나 줄바꿈이 필요하므로, 폴더 만들기를 따로 돌린다.
    parent = path.rsplit("/", 1)[0] if "/" in path else "."
    run(["mkdir", "-p", parent])
    ok, output = run(
        [
            "python3",
            "-c",
            "__import__('pathlib').Path(__import__('sys').argv[1])"
            ".write_bytes(__import__('base64').b64decode(__import__('sys').argv[2]))",
            path,
            encoded,
        ]
    )
    if not ok:
        raise RuntimeError(f"회차 입력을 적지 못했다: {path}{NEWLINE}{output[-400:]}")
    return path


def _execute(command: Sequence[str], timeout: int) -> tuple[bool, str]:
    try:
        completed = subprocess.run(
            list(command),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, f"{timeout}초 안에 끝나지 않았다"
    return completed.returncode == 0, (completed.stdout or "") + (completed.stderr or "")


def ask(launch: Launch, stage: str, payload: dict[str, object]) -> Result:
    """입력을 호스트에 적고 고리 이미지 안에서 한 단계를 실행한다."""
    run = runner_for(launch)
    name = f"{stage}-input.json"
    try:
        put_file(run, f"{launch.io_dir}/{name}", payload)
    except RuntimeError as unwritable:
        return Result("crashed", {"reason": str(unwritable)}, "")
    command = ["python", "-X", "utf8", ENTRYPOINT, stage]
    command += ["--input", f"{IO_INSIDE}/{name}", "--workspace", WORKSPACE_INSIDE]
    if stage == "round":
        command += ["--big-model", launch.big_model, "--small-model", launch.small_model]
        command += ["--model-timeout", str(launch.model_timeout)]
    return read_result(*run(in_container(launch, command)))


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
    """이번 회차가 할 일 하나. 결과를 기다리는 병합이 있으면 그것이 먼저다."""
    delivery = _read_json(launch.delivery_file)
    if delivery:
        return Step({"idle": False, "delivery": delivery})
    ledger = pathlib.Path(launch.event_ledger)
    marker = pathlib.Path(launch.event_marker)
    events = repair_events.unread(ledger, marker)
    if not events:
        return Step({"idle": True})
    # **집은 것까지만** 읽음으로 표시한다. 전체를 표시하면 나머지가 영구히 사라지고, 이벤트
    # 수로 표시하면 깨진 줄이 섞였을 때 그 뒤 이벤트가 매 회차 다시 읽힌다 — 그래서 줄로 센다.
    lines_consumed, first = events[0]
    repair_events.mark_read(lines_consumed, ledger, marker)
    return Step(
        {
            "idle": False,
            "event": first,
            # 시도 횟수를 **한 고장당** 세는 열쇠다.
            "fingerprint": repair_events.fingerprint(first),
            "waiting": len(events) - 1,
        }
    )


def launch_problem(launch: Launch) -> str:
    """컨테이너를 실행할 조건이 갖춰졌는가. 아니면 그 사유, 맞으면 빈 글자.

    고리의 기동 검사와 나누는 이유: 그 검사는 컨테이너 **안**에서 실행되므로 컨테이너가 시작될 수
    있는지를 볼 수 없다.
    """
    run = runner_for(launch)
    needed = (
        (["test", "-f", launch.env_file], "REPAIR_ENV_FILE", launch.env_file),
        (["test", "-d", f"{launch.workspace}/.git"], "REPAIR_WORKSPACE", launch.workspace),
        (["docker", "image", "inspect", launch.loop_image], "REPAIR_LOOP_IMAGE", launch.loop_image),
    )
    for command, knob, value in needed:
        found, output = run(["sudo", *command])
        if not found:
            return (
                f"{knob}이 가리키는 {value}를 {launch.vm or '이 기계'}에서 확인하지 못했다. "
                f"{output.strip()[-300:]}"
            )
    return ""


def _stopped(event: dict[str, object], title: str, result: Result) -> Step:
    """고치지 못하고 끝난 회차를 진단 리포트로 바꾼다."""
    environment = result.action == "refused" and result.payload.get("verdict") == "environment"
    level = "warning" if environment else "success" if result.action == "refused" else "failure"
    evidence = [result.reason or result.output[-1500:]]
    if result.action == "crashed" and result.output.strip():
        # 판정을 내지 못한 회차의 원인은 컨테이너의 출력에만 있다.
        evidence.append(f"출력의 끝부분: {result.output.strip()[-1500:]}")
    for key, label in (("failing_tests", "실패한 시험"), ("pull_request", "PR")):
        if result.payload.get(key):
            evidence.append(f"{label}: {result.payload[key]}")
    return Step(
        {"idle": True, "action": result.action},
        title,
        repair_report.diagnose(event, "environment" if environment else result.action, evidence),
        level,
    )


def attempt_round(launch: Launch, state: dict[str, object], trace_id: str) -> Step:
    """한 고장을 고쳐서 병합한다. 병합했으면 결과를 확인할 기록을 남긴다.

    `"refused"`를 실패로 만들지 않는 이유: 손대지 않기로 한 것은 고리의 고장이 아니다.
    """
    event = cast("dict[str, object] | None", state.get("event"))
    if not event:
        return Step(dict(state))
    problem = launch_problem(launch)
    if problem:
        return _stopped(
            event,
            "자동 수정 고리가 시작하지 못했다",
            Result("cannot_start", {"reason": problem}, ""),
        )
    result = ask(launch, "round", {**event, "trace_id": trace_id})
    if result.action == "deferred":
        # 한도에 막힌 회차는 고장을 처리하지 않았다. 이벤트는 이미 읽음으로 표시됐으므로 다시
        # 발행해야 다음 회차가 처리한다.
        refused = _republish(launch, event, str(state["fingerprint"]))
        return Step(
            {"idle": True},
            "자동 수정 고리를 미뤘다",
            NEWLINE.join(line for line in (result.reason, refused) if line),
            "failure" if refused else "warning",
        )
    if result.action != "integrated":
        titles = {"refused": "자동 수정 고리가 손대지 않기로 했다"}
        return _stopped(
            event, titles.get(result.action, f"자동 수정 고리가 멈췄다: {result.action}"), result
        )
    return _follow(
        launch,
        result,
        {"event": event, "fingerprint": state["fingerprint"], "trace_id": trace_id},
        title="자동 수정 고리가 수정을 병합했다",
        level="success",
        is_revert=False,
    )


def _follow(
    launch: Launch,
    result: Result,
    cause: dict[str, object],
    *,
    title: str,
    level: str,
    is_revert: bool,
) -> Step:
    """방금 병합한 커밋을 다음 회차가 확인하도록 기록한다."""
    commit, pull_request = str(result.payload["commit"]), str(result.payload["pull_request"])
    delivery = {
        **cause,
        "commit": commit,
        "pull_request": pull_request,
        "merged_at": dt.datetime.now(dt.UTC).isoformat(),
        "is_revert": is_revert,
    }
    try:
        if not is_revert:
            attempts = _read_json(launch.attempt_file)
            fingerprint = str(cause["fingerprint"])
            earlier = cast("list[str]", attempts.get(fingerprint) or [])
            _write_json(launch.attempt_file, {**attempts, fingerprint: [*earlier, commit]})
        _write_json(launch.delivery_file, delivery)
    except OSError as unwritable:
        return _escalated(
            delivery, f"병합은 했으나 기록을 남기지 못해 결과를 확인할 수 없다 — {unwritable}"
        )
    return Step(
        {"idle": True},
        title,
        NEWLINE.join(
            [
                f"커밋 {commit[:12]} · {pull_request}",
                "배포와 검증은 GitHub Actions가 한다. 결과는 다음 회차가 확인한다.",
            ]
        ),
        level,
    )


def _escalated(delivery: dict[str, object], *evidence: str) -> Step:
    """병합한 뒤의 일을 사람에게 넘긴다."""
    event = cast("dict[str, object]", delivery["event"])
    merged = f"커밋 {str(delivery['commit'])[:12]} · {delivery['pull_request']}"
    return Step(
        {"idle": True, "action": "escalate"},
        "자동 수정 고리를 사람에게 넘긴다",
        repair_report.diagnose(event, "escalate", [*evidence, merged]),
        "failure",
    )


def settle(launch: Launch, state: dict[str, object]) -> Step:
    """병합한 커밋의 배포·검증 결과를 확인하고 다음 동작을 실행한다.

    기록은 결과가 정해졌을 때만 지운다. 실행이 실패해 결과를 모르면 사람에게 넘기고 지운다 —
    남겨 두면 같은 실패가 회차마다 반복되고 새 이벤트를 처리하지 못한다.
    """
    delivery = cast("dict[str, object] | None", state.get("delivery"))
    if not delivery:
        return Step({"idle": True})
    event = cast("dict[str, object]", delivery["event"])
    fingerprint = str(delivery["fingerprint"])
    commits = cast("list[str]", _read_json(launch.attempt_file).get(fingerprint) or [])
    result = ask(launch, "settle", {**delivery, "attempts": len(commits)})
    if result.action == "pending":
        return Step({"idle": True, "action": "pending"})
    pathlib.Path(launch.delivery_file).unlink(missing_ok=True)
    evidence = [
        result.reason or result.output[-1500:],
        *cast("list[str]", result.payload.get("evidence") or []),
    ]
    if result.action in ("stop", "reverted"):
        _forget(launch.attempt_file, fingerprint)
        _forget(launch.republish_file, fingerprint)
    if result.action == "stop":
        return Step(
            {"idle": True, "action": "stop"},
            "자동 수정 고리가 고장을 고쳤다",
            NEWLINE.join([*evidence, str(delivery["pull_request"])]),
            "success",
        )
    if result.action == "reverted":
        return Step(
            {"idle": True, "action": "reverted"},
            "자동 수정 고리가 수정을 되돌렸다",
            repair_report.diagnose(event, "reverted", evidence),
            "warning",
        )
    if result.action == "retry":
        refused = _republish(launch, event, fingerprint)
        if refused:
            return _escalated(delivery, *evidence, refused)
        return Step(
            {"idle": True, "action": "retry"},
            "자동 수정 고리가 다시 시도한다",
            NEWLINE.join(evidence),
            "warning",
        )
    if result.action == "rollback":
        reverted = ask(
            launch, "revert", {"commits": commits, "trace_id": delivery.get("trace_id", "")}
        )
        if reverted.action == "reverted":
            return _follow(
                launch,
                reverted,
                {
                    "event": event,
                    "fingerprint": fingerprint,
                    "trace_id": delivery.get("trace_id", ""),
                },
                title="자동 수정 고리가 수정을 되돌리는 중이다",
                level="warning",
                is_revert=True,
            )
        evidence.append(
            f"되돌리지 못했다: {reverted.reason or reverted.output[-1000:]} "
            f"{reverted.payload.get('pull_request', '')}"
        )
    return _escalated(delivery, *evidence)


def _read_json(path: str) -> dict[str, object]:
    """보관한 값. 파일이 없으면 빈 값이다."""
    target = pathlib.Path(path)
    return json.loads(target.read_text(encoding="utf-8")) if target.is_file() else {}


def _write_json(path: str, value: dict[str, object]) -> None:
    """적는다. **실패를 숨기지 않는다** — 시도 수를 적지 못하면 상한이 지켜지지 않는다."""
    target = pathlib.Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def _forget(path: str, fingerprint: str) -> None:
    kept = _read_json(path)
    if kept.pop(fingerprint, None) is not None:
        _write_json(path, kept)


#: 같은 고장을 다시 깨울 수 있는 횟수. 시도 상한과 **따로** 둔다 — 미룬 회차는 시도에 세지
#: 않으므로, 이 상한이 없으면 미룸이 10분마다 반복될 수 있다.
MAX_REPUBLISH = 4


def _republish(launch: Launch, event: dict[str, object], fingerprint: str) -> str:
    """같은 고장을 다시 발행한다. 발행했으면 빈 글자, 아니면 그 사유."""
    try:
        counts = _read_json(launch.republish_file)
        sent = int(cast("int", counts.get(fingerprint, 0))) + 1
        _write_json(launch.republish_file, {**counts, fingerprint: sent})
    except OSError as unwritable:
        return (
            f"다시 깨운 횟수를 적지 못해 다시 깨우지 않는다 — {unwritable}. "
            f"그 파일의 경로와 권한을 확인할 것."
        )
    if sent > MAX_REPUBLISH:
        return f"다시 깨우지 않는다 — 같은 고장을 다시 깨우는 상한 {MAX_REPUBLISH}회를 넘겼다."
    if not repair_events.publish(dict(event), pathlib.Path(launch.event_ledger)):
        return "이벤트를 다시 발행하지 못했다 — 이벤트 파일의 경로와 권한을 확인할 것."
    return ""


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
