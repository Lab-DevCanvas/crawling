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

import base64
import json
import os
import pathlib
import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast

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
    python: str = "",
) -> tuple[str, ...]:
    """회차 명령 한 줄. `scripted`를 주면 모형 없이 흐름만 돌린다."""
    command = [
        # 해석기를 설정값으로 받는 이유: 회차는 저장소 의존성과 pytest를 쓴다. 그 둘이 있는
        # 해석기가 어느 것인지는 기계마다 다르고, `python`이 그것이라고 가정하면 첫 회차가
        # `ModuleNotFoundError`로 죽는다 — 그 실패는 "고칠 수 없었다"처럼 보인다.
        python or "python",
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


def run_round(runner, command: Sequence[str]) -> Result:  # noqa: ANN001 — 돌리는 쪽을 주입받는다
    """명령을 돌리고 결과를 읽는다. `runner`는 (명령) → (통과했는가, 출력)이다."""
    ok, output = runner(list(command))
    return read_result(ok, output)


def runner_for(launch: Launch, timeout: int = 3600):
    """일이 **돌아야 하는 기계에서** 돌리는 `runner`.

    기계 이름이 비면 이 기계에서 돈다. 비지 않으면 그 기계로 보낸다 — 작업 복사본과 pytest와
    배포 도구가 있는 자리가 오케스트레이터가 아니기 때문이다. 오케스트레이터 컨테이너의
    `/repo`는 읽기 전용이고 저장소 의존성도 없으므로, 거기서 회차를 돌리면 고리는 아무것도
    고치지 못하고 빨간 알림만 쌓는다.

    셸 한 줄로 만들지 않고 인자 목록 그대로 보내는 이유: 원격으로 보내는 울타리
    (`remote.fence`)가 `&&`·`>`·`;`를 거절한다. 그 울타리는 오류 본문에 그런 글자가 섞여
    들어오는 것도 막으므로, 작업 폴더는 셸이 아니라 `env -C`로 정한다.
    """
    return _runner(launch, timeout, inside=False)


def round_runner(launch: Launch, timeout: int = 3600):
    """회차를 돌리는 `runner`. 이미지가 정해져 있으면 **그 안에서** 돈다.

    배포·검증·되돌리기와 가르는 이유: 그쪽은 gcloud와 docker가 필요하고 그 둘은 호스트에
    있다. 회차 쪽은 저장소 의존성과 pytest와 맞는 해석기 판이 필요하고 그것은 이미지에 있다.
    한 runner로 둘을 다 보내면 어느 한쪽이 반드시 자기 도구 없는 자리에서 돈다.
    """
    return _runner(launch, timeout, inside=True)


def _runner(launch: Launch, timeout: int, *, inside: bool):
    from scripts.orchestration.remote import RemoteHost, wherever

    host = RemoteHost(project=launch.project, zone=launch.zone, name=launch.vm)

    def run(command: Sequence[str]) -> tuple[bool, str]:
        if inside and launch.loop_image:
            inner = in_container(launch, command)
        else:
            inner = ["env", "-C", launch.workspace, *[str(part) for part in command]]
        return _execute(wherever(host, inner), launch.workspace, timeout)

    return run


#: 컨테이너 안에서 작업 복사본과 입력이 보이는 자리. 호스트 경로와 다르므로 회차에 넘기는
#: `--workspace`와 `--input`도 이 자리를 가리켜야 한다.
WORKSPACE_INSIDE = "/workspace"
#: 배포 후 검증을 하는 자리. 회차 쪽과 같은 값을 쓴다.
VERIFY_SCRIPT = "scripts/verify_deployment.py"
IO_INSIDE = "/io"


def in_container(launch: Launch, arguments: Sequence[str]) -> list[str]:
    """회차를 **고리 이미지 안에서** 돌리는 명령.

    호스트에서 그대로 돌리지 않는 이유: 회차가 쓰는 넷(저장소 의존성·pytest·git·gh)이 어느
    자리에도 다 있지 않다. 호스트의 해석기는 이 저장소의 PEP 695 문법을 읽지 못해 **시험 수집이
    통째로 터지고**, 그 빨강이 "고치기 전부터 빨갰다"로 읽혀 모든 회차가 거절된다.

    `--user`로 호스트 사용자를 주는 이유: 빼면 git이 걸어 준 복사본을 "dubious ownership"으로
    거절한다. 보호를 끄는 쪽(`safe.directory`)보다 맞는 사용자로 도는 쪽이 문제에 더 가깝다.
    `HOME`을 함께 주는 이유는 그 사용자의 집이 이미지 안에 없어서다.

    배포와 되돌리기는 이 길로 보내지 않는다 — 그쪽은 gcloud와 docker가 필요하고 그 둘은
    호스트에 있다.
    """
    # 자격증명은 **파일로** 넣는다. 명령줄에 실으면 그 기계의 프로세스 목록과 작업 로그에
    # 그대로 남는다 — 고리의 토큰은 사람의 구독에 달린 값이다.
    secrets = ["--env-file", launch.env_file] if launch.env_file else []
    # gh 로그인은 사람이 **호스트의 집**에 만든 것이고, 컨테이너의 집은 `/tmp`다. 걸어 주지
    # 않으면 기동 검사의 `gh auth status`에서 멈춘다. 읽기 전용인 이유: 고리가 그 자격증명을
    # 고쳐 쓸 일이 없다.
    signed_in = ["-v", f"{launch.gh_config}:/tmp/.config/gh:ro"] if launch.gh_config else []
    return [
        "sudo",
        "docker",
        "run",
        "--rm",
        "--user",
        f"{launch.run_as}",
        "-e",
        "HOME=/tmp",
        "-e",
        "PYTHONIOENCODING=utf-8",
        *secrets,
        *signed_in,
        "-v",
        f"{launch.workspace}:{WORKSPACE_INSIDE}",
        "-v",
        f"{launch.io_dir}:{IO_INSIDE}",
        "-w",
        WORKSPACE_INSIDE,
        # 진입점은 **부르려는 것 자체**로 바꾼다. 이미지의 진입점은 API를 띄우는 것이고,
        # 여기에 `python`을 박으면 명령의 첫 칸과 겹쳐 `python python ...`이 된다.
        "--entrypoint",
        str(arguments[0]),
        launch.loop_image,
        *[str(part) for part in arguments[1:]],
    ]


def put_file(run, path: str, payload: dict[str, object]) -> str:  # noqa: ANN001
    """회차에 넘길 값을 **일이 도는 기계의 호스트에** 적는다. 적힌 경로를 돌려준다.

    오케스트레이터에 적으면 원격에서 도는 회차가 그 파일을 읽지 못한다 — 그 실패는
    "입력이 없다"가 아니라 회차가 죽은 모양으로 나타난다.

    해석기를 **받지 않는다.** 한때 `REPAIR_PYTHON`을 넘겼는데 그 값은 고리 이미지 **안**의
    해석기를 가리키고, 이 함수는 호스트에서 돈다 — 그 경로가 호스트에 없으면 "입력을 적지
    못했다"로 죽고, 그 실패는 배포가 끝난 뒤 정산 단계에서 터진다. 여기 필요한 것은 표준
    라이브러리뿐이므로 그 기계의 `python3`로 충분하다.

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


def shell_runner(cwd: str, timeout: int = 3600):
    """이 기계에서 돌리는 `runner`. 이 폴더가 subprocess 밖의 것을 쓰지 않는 이유는 머리말에 있다."""

    def run(command: Sequence[str]) -> tuple[bool, str]:
        return _execute(command, cwd, timeout)

    return run


def _execute(command: Sequence[str], cwd: str, timeout: int) -> tuple[bool, str]:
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
    return completed.returncode == 0, (completed.stdout or "") + (completed.stderr or "")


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
    #: 한 고장에 몇 번 시도했는지 적어 두는 자리. 회차 밖에 있어야 상한이 뜻을 갖는다.
    attempt_file: str = ""
    #: 마지막으로 검증을 통과한 리비전. 되돌아갈 자리가 없으면 되돌리기는 사람을 부른다.
    accepted_file: str = ""
    #: 같은 고장을 몇 번 다시 깨웠는지. 시도 상한과 따로 센다(미룸은 시도에 세지 않는다).
    republish_file: str = ""
    #: 되돌리기 줄이 돌아야 하는 기계. 오케스트레이터에는 그 컨테이너가 없다.
    vm: str = ""
    zone: str = ""
    project: str = ""
    #: 저장소 의존성과 pytest가 있는 해석기. 비면 그 기계의 `python`을 쓴다.
    python: str = ""
    #: 회차가 도는 이미지. 비면 그 기계에서 그대로 돈다(해석기 판이 맞는 기계에서만 뜻이 있다).
    loop_image: str = ""
    #: 그 컨테이너가 될 사용자. 걸어 준 복사본의 주인이어야 git이 거절하지 않는다.
    run_as: str = ""
    #: 회차에 넘길 입력을 적는 폴더. 작업 복사본 **밖**이어야 한다.
    io_dir: str = ""
    #: 고리의 자격증명이 든 파일. 명령줄이 아니라 파일로 넣는다 — 명령줄은 프로세스 목록과
    #: 작업 로그에 남는다.
    env_file: str = ""
    #: 사람이 호스트에 만든 gh 로그인 폴더. 컨테이너의 집은 호스트의 집이 아니다.
    gh_config: str = ""
    #: 배포가 도는 폴더. 되돌린 컨테이너가 쓸 `.env`가 그 자리에 있다.
    deploy_dir: str = "."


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
    if not events:
        return Step({"idle": True})
    # **집은 자리까지만** 읽은 자리로 넘긴다. 전체를 넘기면 나머지가 영구히 사라지고, 이벤트
    # 수로 넘기면 깨진 줄이 섞였을 때 그 뒤 이벤트가 매 회차 다시 읽힌다 — 그래서 줄로 센다.
    lines_consumed, first = events[0]
    repair_events.mark_read(lines_consumed, ledger, marker)
    return Step(
        {
            "idle": False,
            "event": first,
            # 이 고장의 지문. 시도 횟수를 **한 고장당** 세는 열쇠다.
            "fingerprint": repair_events.fingerprint(first),
            "waiting": len(events) - 1,
        }
    )


def _launch_problem(launch: Launch, run) -> str | None:  # noqa: ANN001
    """컨테이너를 띄울 수 있는가. 못 하면 **그 손잡이의 이름을 적어** 그 사유.

    기동 검사와 가르는 이유: 그쪽은 컨테이너 **안**에서 돌아서 자기가 뜰 수 있었는지를 볼 수
    없다. 걸어 줄 파일이 없으면 `docker run`이 먼저 죽고, 그 모양은 사람에게 "고리가 멈췄다"로만
    보인다 — 고쳐야 하는 것은 손잡이 하나인데.
    """
    if not launch.loop_image:
        return None
    needed = [
        (
            launch.env_file,
            "REPAIR_ENV_FILE",
            "고리의 자격증명이 든 파일 — 없으면 모형을 부를 수 없다",
        ),
        (
            launch.gh_config,
            "REPAIR_GH_CONFIG",
            "gh 로그인 폴더 — 없으면 밀고 병합하는 단계에서 끊긴다",
        ),
        (
            launch.workspace,
            "REPAIR_WORKSPACE",
            "고리가 일하는 작업 복사본 — 사람이 한 번 만들어 둔다",
        ),
        (
            launch.deploy_dir,
            "REPAIR_DEPLOY_DIR",
            "배포가 도는 폴더 — 되돌린 컨테이너가 쓸 `.env`가 그 자리에 있다",
        ),
    ]
    for value, knob, why in needed:
        if not value:
            return f"{knob}이 비어 있다 — {why}."
        found, _ = run(["test", "-e", value])
        if not found:
            return f"{knob}이 가리키는 {value}가 그 기계에 없다 — {why}."
    return None


def attempt_round(launch: Launch, state: dict[str, object], trace_id: str) -> Step:
    """회차를 돌리고 그 결과를 상태와 알림으로 바꾼다.

    `"refused"`를 실패로 만들지 않는 이유: 손대지 않기로 한 것은 고장이 아니다. 빨간불로 바꾸면
    사람이 고칠 것이 없는 회차를 날마다 들여다보게 되고, 그러면 빨간불이 뜻을 잃는다.
    """
    if state.get("idle"):
        return Step({"idle": True})
    host = runner_for(launch)
    # **컨테이너를 띄우기 위한 조건은 여기서만 볼 수 있다.** 기동 검사는 컨테이너 안에서 도므로
    # "그 컨테이너가 뜰 수 있는가"를 구조적으로 보지 못한다 — 걸어 줄 파일이 없으면 `docker
    # run`이 먼저 죽고, 그 실패는 `cannot_start`가 아니라 `crashed`로 보고된다. 사람이 보는
    # 사유가 "고리가 멈췄다: crashed"가 되는 자리다.
    missing = _launch_problem(launch, host)
    if missing:
        return Step(
            {"idle": True, "action": "cannot_start"},
            "자동 수정 고리가 시작하지 못했다",
            missing,
            "failure",
        )
    event = dict(cast(dict[str, object], state.get("event") or {}))
    # 입력은 **호스트에** 적고(그 폴더를 컨테이너에 걸어 준다), 회차는 이미지 안에서 돈다.
    put_file(host, launch.round_input, {**event, "trace_id": trace_id})
    run = round_runner(launch)
    result = run_round(
        run,
        round_command(
            "round",
            input_path=_inside(launch, launch.round_input),
            workspace=_inside_workspace(launch),
            big_model=launch.big_model,
            small_model=launch.small_model,
            model_timeout=launch.model_timeout,
            python=launch.python,
        ),
    )
    if result.action == "deferred":
        # 한도에 막힌 회차는 **고장을 소비하지 않았다.** 이벤트는 이미 읽은 자리로 넘어갔으므로
        # 다시 발행해 다음 회차가 집게 한다 — 그러지 않으면 한도에 막힌 날의 고장이 사라진다.
        again = _republish(launch, state)
        return Step(
            {"idle": True},
            "자동 수정 고리를 미뤘다",
            result.reason + ("" if again else NEWLINE + _why_not_again(launch, state)),
            "warning" if again else "failure",
        )
    if result.action == "refused":
        return Step(
            {"idle": True},
            "자동 수정 고리가 손대지 않기로 했다",
            result.reason,
            "success",
        )
    if result.action == "suite_dirty":
        # **고리가 고칠 것이 아니다.** 고치기 전부터 빨간 저장소에서는 어떤 회차도 증거를 만들
        # 수 없다. 사유 대신 **어느 시험인지**를 실어 보낸다 — 그것이 사람이 할 일이다.
        return Step(
            {"idle": True, "action": "suite_dirty"},
            "자동 수정 고리가 아무것도 재지 못했다",
            result.reason + NEWLINE + str(result.payload.get("failing_tests", "")),
            "failure",
        )
    if result.action != "integrated":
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
            # 뒤 단계가 쓴다 — 지문은 시도 수를, 이벤트는 재시도 재발행을 위한 것이다.
            "fingerprint": state.get("fingerprint", ""),
            "event": state.get("event"),
            # 고리가 커밋한 SHA. 배포하는 쪽이 **그 SHA가 지금 HEAD인지 확인한 뒤에만** 배포한다.
            "commit": result.payload.get("commit", ""),
            "detail": result.payload.get("detail"),
            "plan_violations": result.payload.get("plan_violations"),
        }
    )


#: 배포와 되돌리기가 쓰는 것. **회차 자리가 아니라 그 기계의 호스트**에 있어야 한다.
DEPLOYMENT_TOOLS: tuple[tuple[str, str], ...] = (
    ("gcloud", "배포와 되돌리기를 그 기계로 보낸다"),
    ("docker", "되돌리기가 이미지 태그를 돌리고 컨테이너를 다시 띄운다"),
)


#: 배포 스크립트가 "없으면 멈춘다"고 선언하는 꼴: `: "${KEY:?사유}"`.
_GUARD = re.compile(r'^:\s*"\$\{([A-Z_][A-Z0-9_]*):\?')


def _guarded_keys(run, workspace: str) -> list[str]:  # noqa: ANN001
    """배포 스크립트가 **없으면 멈추겠다고 선언한** 환경값의 이름들.

    목록을 여기 적지 않고 그 스크립트에서 읽는 이유: 두 벌이 되면 한쪽만 늘어나고, 늘어난 쪽이
    조용히 이긴다. 셸로 긁지 않고 파이썬으로 읽는 이유: 원격으로 보내는 울타리가 `$`·`>`·`|`를
    거절하므로, 긁는 식을 명령줄에 실으면 그 울타리를 지나지 못한다.
    """
    found, output = run(["cat", f"{workspace}/scripts/gcp_deploy.sh"])
    if not found:
        return []
    return [
        match.group(1) for match in (_GUARD.match(line) for line in output.splitlines()) if match
    ]


def _deployment_problem(run, workspace: str = "") -> str | None:  # noqa: ANN001
    """배포를 집행할 자리에 도구가 있는가. 없으면 그 사유.

    회차 쪽 기동 검사와 **가른다**: 두 일이 다른 기계에서 돈다. 합쳐 두었더니 회차 자리에 없는
    gcloud를 요구해 모든 회차가 시작조차 하지 못했다. 집행 쪽에 두는 이유는 이 검사가 보는
    자리가 집행이 도는 자리이고, 이 모듈은 표준 라이브러리만 쓰기 때문이다.
    """
    for tool, why in DEPLOYMENT_TOOLS:
        found, _ = run(["sh", "-lc", f"command -v {tool}"])
        if not found:
            return f"{tool}가 배포를 집행할 자리에 없다 — {why}."
    # **도구만으로는 모자란다.** 배포 스크립트는 없으면 멈추겠다고 선언한 환경값이 있고, 고리의
    # ssh 세션에는 사람의 셸 환경이 없다. 그 값이 비면 배포는 넷째 줄에서 끝나고, 그 실패는
    # 고치려던 자리와 무관한 결말(재시도·되돌리기)로 흘러간다.
    for key in _guarded_keys(run, workspace or "."):
        present, _ = run(["sh", "-lc", f'test -n "${key}"'])
        if not present:
            return (
                f"{key}가 배포를 집행할 환경에 없다 — `scripts/gcp_deploy.sh`가 없으면 멈추겠다고 "
                f"적어 둔 값이다. 그 기계의 배포 환경에 넣어야 한다."
            )
    return None


def deploy_and_verify(launch: Launch, state: dict[str, object]) -> Step:
    """배포하고 **검증한다** — 한 걸음이다.

    나누면 검증이 건너뛰어지는 경로(앞이 예외로 죽는 길)가 생기고, 그 경로로 끝난 회차는
    **검증되지 않은 리비전이 도는 상태**인데 화면에서는 실패로만 보인다.
    """
    if state.get("idle"):
        return Step(dict(state))
    run = runner_for(launch)
    # **고리가 커밋한 것이 지금 HEAD인가.** 배포는 커밋된 HEAD를 묶으므로, 다른 것이 HEAD이면
    # 배포되는 소스에 이번 수정이 없거나 남의 변경이 함께 실린다. 그 배포는 성공하고 검증도
    # 통과할 수 있다 — 틀린 것을 검증한 초록이다.
    committed = str(state.get("commit", ""))
    head = _head(run)
    if not committed or committed != head:
        return Step(
            {"idle": True},
            "자동 수정 고리가 배포하지 않았다",
            f"고리가 커밋한 {committed or '(없음)'}이 작업 복사본의 HEAD({head or '읽지 못함'})가 "
            f"아니다 — 배포는 커밋된 HEAD를 묶으므로 이 배포는 다른 것을 올린다.",
            "failure",
        )
    # 배포를 집행할 자리에 도구가 있는가 — **배포 직전에** 본다. 돌다가 알면 반쯤 배포된
    # 상태가 남고, 그 실패는 "고치지 못했다"처럼 보인다.
    missing = _deployment_problem(run, launch.workspace)
    if missing:
        return Step({"idle": True}, "자동 수정 고리가 배포하지 못했다", missing, "failure")
    # 배포 스크립트는 프로젝트를 **인자로** 요구한다. 빼고 부르면 첫 줄에서 사용법 오류로
    # 끝나고, 그 실패는 "기동하지 못했다"로 보여 고치려던 자리와 전혀 다른 곳을 보게 만든다.
    healthy, log = run(["bash", "scripts/gcp_deploy.sh", launch.project])
    verified: bool | None = None
    if healthy:
        # **저장소 의존성이 있는 자리에서** 잰다. 배포 후 검증은 `httpx`·`pymongo`와 이
        # 저장소의 모듈을 들여오므로, 호스트에서 돌리면 `ModuleNotFoundError`가 나고 그것이
        # "검증 실패"로 기록된다 — 회차를 이미지로 옮긴 바로 그 이유가 이쪽에도 걸린다.
        verified, verify_log = round_runner(launch)(
            [launch.python or "python", "-X", "utf8", "scripts/verify_deployment.py"]
        )
        log += NEWLINE + verify_log
    return Step({**state, "healthy": healthy, "verified": verified, "log": log[-2000:]})


def settle(launch: Launch, state: dict[str, object]) -> Step:
    """다음 걸음을 회차 쪽에 묻고, 되돌려야 하면 되돌린 뒤 **그 상태까지 다시 묻는다.**

    되돌리기 절차도 회차가 값으로 준다 — 이 폴더는 판정부를 불러올 수 없으므로 여기 적으면
    배포가 아는 되돌리기와 고리가 아는 되돌리기가 둘이 된다.
    """
    if state.get("idle"):
        return Step({"idle": True})
    run = runner_for(launch)
    # 한 고장에 몇 번째 시도인가. **회차 밖에 적어 둔다** — 한 회차 안에서만 세면 그 수는 늘
    # 1이고, 상한도 되돌리기도 재시도도 돌지 않는다. 고장 지문이 같으면 같은 고장으로 센다.
    fingerprint = str(state.get("fingerprint", ""))
    try:
        attempts = _bump_attempt(launch.attempt_file, fingerprint)
    except OSError as unwritable:
        # **여기서 죽지 않는다.** 이 자리는 이미 배포가 끝난 뒤다. 죽으면 그 배포의 결과
        # (검증을 통과했는지, 되돌려야 하는지)가 아무 데도 남지 않고, 검증되지 않은 리비전이
        # 그대로 돌 수 있다. 회차 시작의 쓰기 실패("돌지 않는 쪽이 맞다")와는 무게가 다르다.
        return Step(
            {"idle": True, "action": "escalate"},
            "자동 수정 고리를 사람에게 넘긴다",
            f"배포까지 갔는데 시도 수를 적지 못했다 — {unwritable}. 지금 도는 리비전"
            f"({state.get('commit', '(모름)')})이 검증을 통과했는지 이 고리는 더 말할 수 없다.",
            "failure",
        )
    asked: dict[str, object] = {
        # 배포한 것은 커밋이다. 추적 식별자를 적으면 "무엇이 배포됐는가"에 틀린 답이 남는다.
        "revision": state.get("commit", ""),
        "healthy": state.get("healthy"),
        "verified": state.get("verified"),
        "attempts": attempts,
        "last_accepted": _last_accepted(launch.accepted_file),
        "container": launch.container,
        "image": launch.image,
        "vm": launch.vm,
        "zone": launch.zone,
        "python": launch.python,
        # 되돌리기가 돌 자리와, 되돌아간 자리를 **무엇으로** 재는지. 판정부는 순서만 정하고
        # 자리는 집행이 안다 — 판정부에서 해석기 이름을 정하면 그 기계에 없는 이름이 박히고,
        # 그 실패가 "되돌린 자리도 성하지 않다"는 가장 나쁜 보고가 된다.
        "deploy_dir": launch.deploy_dir,
        "verify": _verify_argv(launch),
        "trace_id": state.get("trace_id", ""),
    }
    result = _ask_settle(launch, runner_for(launch), asked)
    if result.action == "rollback":
        rolled, transcript = _roll_back(run, result)
        result = _ask_settle(launch, run, {**asked, "rollback_verified": rolled})
        result = Result(result.action, result.payload, transcript)
    if result.action == "stop":
        # 검증을 통과한 자리다. 다음 회차가 되돌아갈 곳이고, 이 고장의 시도 수는 끝났다.
        _remember_accepted(launch.accepted_file, str(asked["revision"]))
        _clear_attempt(launch.attempt_file, fingerprint)
    if result.action == "retry":
        # **재시도는 다음 걸음이어야 한다.** 알림으로 끝내면 검증을 통과하지 못한 리비전이
        # 그대로 돌고 아무도 되돌리지 않는다. 같은 고장을 다시 발행해 다음 회차가 집게 한다.
        if not _republish(launch, state):
            return Step(
                {"idle": False, "action": "escalate", "attempts": attempts},
                "자동 수정 고리를 사람에게 넘긴다",
                str(state.get("republish_failed") or "")
                + f"다시 시도해야 하는데 재발행 상한 {MAX_REPUBLISH}회를 넘겼다 — "
                f"같은 고장을 10분마다 영원히 다시 돌리지 않는다.{NEWLINE}{result.reason}",
                "failure",
            )
    return Step(
        {"idle": False, "action": result.action, "attempts": attempts},
        f"자동 수정 고리 회차: {result.action}",
        NEWLINE.join(
            [
                result.reason,
                f"추적: {state.get('trace_id', '')}",
                f"이 고장의 시도: {attempts}번째",
            ]
        ),
        "success"
        if result.action == "stop"
        else ("failure" if result.action in ("escalate", "crashed") else "warning"),
    )


def _counts(path: str) -> dict[str, object]:
    try:
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_counts(path: str, counts: dict[str, object]) -> None:
    """적는다. **실패를 삼키지 않는다.**

    삼켰더니 상한이 조용히 죽었다: 상태 파일을 쓰지 못하면 시도 수가 늘 1로 돌아가고, 그러면
    되돌리기도 사람 부르기도 영원히 닿지 않는다 — 아무 신호 없이. 상한을 지킬 수 없는 고리는
    돌지 않는 쪽이 맞다.
    """
    target = pathlib.Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(counts, ensure_ascii=False), encoding="utf-8")


def _bump_attempt(path: str, fingerprint: str) -> int:
    counts = _counts(path)
    now = int(cast(int | str, counts.get(fingerprint, 0) or 0)) + 1
    counts[fingerprint] = now
    _write_counts(path, counts)
    return now


def _clear_attempt(path: str, fingerprint: str) -> None:
    counts = _counts(path)
    if counts.pop(fingerprint, None) is not None:
        _write_counts(path, counts)


def _last_accepted(path: str) -> str | None:
    """마지막으로 검증을 통과한 리비전. 없으면 되돌아갈 자리가 없다는 뜻이다."""
    try:
        return pathlib.Path(path).read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def _remember_accepted(path: str, revision: str) -> None:
    """마지막으로 받아들인 리비전을 적는다. 실패는 삼키지 않는다 — 되돌아갈 자리를 잃는다."""
    if not revision:
        return
    target = pathlib.Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(revision, encoding="utf-8")


#: 같은 고장을 다시 깨울 수 있는 횟수. 시도 상한과 **따로** 둔다 — 미룬 회차는 시도에 세지
#: 않으므로, 재발행만 세는 자리가 없으면 미룸이 영원히 반복될 수 있다.
MAX_REPUBLISH = 4


def _why_not_again(launch: Launch, state: dict[str, object]) -> str:
    """다시 깨우지 않는 **진짜 사유**. 상한과 쓰기 실패는 사람이 할 일이 전혀 다르다.

    둘을 한 문구로 적었더니 환경 실패가 상한 판정으로 둔갑했다 — 이 고리를 만드는 동안 계속
    쫓던 바로 그 모양이다.
    """
    unwritable = str(state.get("republish_failed") or "")
    if unwritable:
        return (
            f"{unwritable} — 몇 번째인지 셀 수 없으면 다시 깨우지 않는다(상한을 지킬 수 없는 "
            f"고리는 돌지 않는 쪽이 맞다). 고쳐야 하는 것은 그 파일의 자리와 권한이다."
        )
    return (
        f"이 고장은 다시 깨우지 않는다 — 재발행 상한 {MAX_REPUBLISH}회를 넘겼다. 사람이 볼 일이다."
    )


def _republish(launch: Launch, state: dict[str, object]) -> bool:
    """같은 고장을 다시 발행한다. 상한을 넘겼으면 발행하지 않고 `False`를 돌려준다.

    상한을 두는 이유: 재발행은 **다음 회차를 부르는 일**이다. 세지 않으면 재발행으로 끝나는
    결말(미룸, 재시도) 하나가 10분마다 영원히 같은 일을 다시 시킨다 — 고칠 수 없는 고장에
    사람이 쓸 한도를 태우는 길이 그것이다.
    """
    from scripts.orchestration import repair_events

    event = state.get("event")
    if not isinstance(event, dict):
        return False
    fingerprint = str(state.get("fingerprint", ""))
    try:
        sent = _bump_attempt(launch.republish_file, fingerprint)
    except OSError as unwritable:
        # **여기서 죽지 않는다.** 쓰기 실패를 올리면 "미뤘다"는 통지가 사람에게 가기 전에
        # 작업이 죽는다 — 한도에 막힌 날 아무도 그 사실을 모른다. 세지 못하면 다시 부르지
        # 않는 쪽이 안전하고(상한을 지킬 수 없으면 돌지 않는다), 그 사유는 알림에 실린다.
        state["republish_failed"] = f"재발행 수를 적지 못했다 — {unwritable}"
        return False
    if sent > MAX_REPUBLISH:
        return False
    return repair_events.publish(dict(event), pathlib.Path(launch.event_ledger))


def _head(run) -> str:  # noqa: ANN001
    """작업 복사본의 지금 HEAD. 읽지 못하면 빈 글자다 — 그 상태는 배포로 가지 않는다."""
    ok, output = run(["git", "rev-parse", "HEAD"])
    return output.strip().splitlines()[-1] if ok and output.strip() else ""


def _inside(launch: Launch, path: str) -> str:
    """호스트 경로를 **컨테이너 안에서 보이는 자리**로. 이미지를 쓰지 않으면 그대로다."""
    if not launch.loop_image:
        return path
    # **이름만 떼지 않는다.** 떼면 하위 폴더를 쓰는 날 조용히 어긋나고, 같은 이름의 다른 파일이면
    # 더 나쁘다. 걸어 준 폴더 기준의 상대 경로로 옮기고, 그 폴더 밖이면 **터진다** — 조용히
    # 엉뚱한 자리를 가리키는 것보다 낫다.
    relative = os.path.relpath(path, launch.io_dir).replace(os.sep, "/")
    if relative.startswith(".."):
        raise ValueError(
            f"{path}는 컨테이너에 걸어 준 {launch.io_dir} 밖이다 — 그 자리는 회차에서 보이지 않는다."
        )
    return f"{IO_INSIDE}/{relative}"


def _inside_workspace(launch: Launch) -> str:
    return WORKSPACE_INSIDE if launch.loop_image else launch.workspace


def _ask_settle(launch: Launch, run, asked: dict[str, object]) -> Result:  # noqa: ANN001
    """정산은 **판정만** 한다 — 집행하지 않으므로 이미지 안에서 돌 필요가 없다."""
    put_file(run, launch.settle_input, asked)
    return run_round(
        round_runner(launch),
        round_command(
            "settle",
            input_path=_inside(launch, launch.settle_input),
            workspace=_inside_workspace(launch),
            python=launch.python,
        ),
    )


def _verify_argv(launch: Launch) -> list[str]:
    """배포 후 검증을 **저장소 의존성이 있는 자리에서** 돌리는 명령.

    되돌리기는 호스트에서 돌므로, 그 안에서 검증만은 고리 이미지로 들어가야 한다 — 검증은
    `httpx`·`pymongo`와 이 저장소의 모듈을 들여오고 호스트에는 그것이 없다.
    """
    inner = [launch.python or "python", "-X", "utf8", VERIFY_SCRIPT]
    return in_container(launch, inner) if launch.loop_image else inner


def _roll_back(run, result: Result) -> tuple[bool, str]:  # noqa: ANN001
    """되돌린다. 한 줄이라도 실패하면 **거기서 멈춘다** — 이어서 돌리면 절반 되돌아간 상태가 남고,
    그 상태는 무엇이 도는지 말해 주지 않는다."""
    commands = result.payload.get("rollback_commands") or []
    transcript = []
    for step in cast(list[list[str]], commands):
        # 셸을 거치지 않는다. 한때 `bash -lc`로 이어 붙인 한 줄을 보냈는데, 그 줄을 그 기계로
        # 보내는 울타리가 `&`를 거절해 되돌리기가 집행 직전에 예외로 죽었다 — 검증을 통과하지
        # 못한 리비전이 그대로 돌면서 아무도 되돌리지 않는 상태다.
        argv = [str(part) for part in step]
        ok, output = run(argv)
        transcript.append(f"$ {' '.join(argv)}{NEWLINE}{output[-600:]}")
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
