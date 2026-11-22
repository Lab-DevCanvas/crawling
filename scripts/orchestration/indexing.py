"""
색인을 **벡터 저장소가 있는 기계에서** 한 회차씩 돌린다.

## 왜 원격 실행이 선택이 아니라 강제인가

벡터 저장소는 관리형 데이터베이스가 아니라 색인 기계 안의 컨테이너이고, 데이터는 그 기계의
디스크 볼륨에 있다. 접속 주소의 호스트 이름은 **컨테이너 묶음 안에서만 풀리는 이름**이고
포트를 밖으로 내보내지 않는다 — 그 묶음 밖에서는 주소 자체가 존재하지 않는다.

그래서 색인은 **그 기계에서, 그 묶음 안에서** 돌아야 한다. 오케스트레이터가 다른 기계에 있는
한 원격 실행 수단이 필요하고, 그것은 구성 취향이 아니라 저장소의 위치가 정한 결과다.

## 왜 한 번만 돌리고 끝내는가

지금은 워커가 상시 떠서 짧은 주기로 큐를 확인한다. 그 방식은 **"지금 색인이 돌고 있나"를 밖에서
알 수 없다** — 컨테이너가 살아 있다는 것만 보인다. 한 회차씩 돌리면 회차마다 시작·끝·결과가
남는다. 진입점이 이미 한 회차 모드와 요약 출력을 가지고 있어 새로 만들 것이 없다.

## 왜 `cd`를 쓰지 않고 절대 경로와 `sudo`만 쓰는가

원격 접속은 **부르는 쪽의 신원에서 파생된 사용자**로 들어간다. 배포 묶음이 사는 디렉터리는 그
사용자의 것이 아니고 그 **부모 디렉터리가 그 사용자에게 닫혀 있다** — 그래서 평범한 셸로는
`cd`가 거절된다. 배포 스크립트는 같은 자리를 root로 들어가므로 그 벽을 보지 못한다.

이 사실이 색인 회차 **아홉 번을 전부 실패시켰다**(2026-11-18~11-22, 성공 0회). 사유는 매번
`cd: ... Permission denied` 하나였고, 그 뒤 명령은 아예 돌지 않았다.

그래서 디렉터리를 만지는 일은 **전부 특권 명령의 인자로** 들어간다: 작업 디렉터리를 옮기지
않고, 환경파일과 묶음 파일을 디렉터리에 붙인 절대 경로로 주고, 맨 앞에 `sudo`를 둔다. 비특권
셸이 하는 일은 `sudo`를 부르는 것뿐이라 닫힌 디렉터리를 들여다볼 필요가 없다.

## 재시도를 여기서 세지 않는다

재시도와 포기 판단은 **작업 상태를 들고 있는 데이터베이스가 소유한다** — 실패 횟수를 세고,
다음 시도 시각을 미루고, 한도를 넘으면 포기로 표시한다. 오케스트레이터가 그 위에서 또 세면
같은 실패가 두 번 세어져 **설계보다 빨리 포기 상태에 닿는다.**

나중에 그 소유권을 오케스트레이터로 옮길 수 있다. 옮길 때 고칠 자리가 흩어지지 않도록 횟수를
`dags/_config.py`의 값 하나로 두고, 이 모듈은 횟수를 아예 모른다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Final

from scripts.orchestration.containers import CommandResult, Runner, run_subprocess
from scripts.orchestration.diagnostics import IncidentReport, command_report
from scripts.orchestration.remote import RemoteHost, wherever
from scripts.orchestration.trace import docker_env_args

#: 색인 한 회차를 돌리는 진입점. `--once`가 한 회차만 돌고 요약을 출력하게 한다.
SYNC_ENTRYPOINT: Final = ("python", "scripts/run_search_sync.py", "--once")

#: 하루 신규 임베딩 요청 수 상한을 넘기는 인자. 비용 상한이 아니라 **요청 수** 상한이다.
BUDGET_FLAG: Final = "--max-new-per-day"

#: 전수 색인 진입점 — 세대 하나를 처음부터 다시 색인한다.
REINDEX_ENTRYPOINT: Final = ("python", "scripts/index_ai_search.py", "--all")

#: 한 번에 처리할 공고 수를 넘기는 인자.
BATCH_FLAG: Final = "--limit"

#: 전수 색인이 새로 만들 청크 수의 상한을 넘기는 인자.
#:
#: **증분과 다른 인자를 쓴다.** 증분은 "하루 신규 임베딩 요청 수"로 조이고(`BUDGET_FLAG`),
#: 전수는 "이 회차에 새로 만들 청크 수"로 조인다. 처음에 증분의 인자를 전수에도 넘겼는데 전수
#: 진입점에는 그 인자가 없어서 **모든 회차가 인자 오류로 끝났다** — 명령 문자열만 고정한 테스트는
#: 그것을 보지 못했다. 지금은 넘기는 인자가 진입점에 실제로 있는지 테스트가 대조한다.
REINDEX_BUDGET_FLAG: Final = "--max-new-chunks"


#: 요약에 들어 있는 수치의 이름. 진입점이 내보내는 것과 같아야 한다.
#:
#: `deferred`는 **한도에 걸려 미뤄진 작업 수**다. 이 수치가 없던 때에는 예산이 바닥나면 다른
#: 수치가 모두 0이 되어 "할 일이 없었다"와 구별되지 않았고, 큐가 그대로인데 회차가 초록으로
#: 끝났다 — 경고도 없었다.
SUMMARY_KEYS: Final = ("received", "done", "failed", "embedded", "reused", "deferred")


class MalformedSummary(ValueError):
    """회차가 요약을 내놓지 않았거나 읽을 수 없는 모양으로 내놓았다."""


@dataclass(frozen=True)
class ComposeTarget:
    """그 기계에서 색인 컨테이너를 띄우는 데 필요한 것."""

    directory: str
    compose_file: str
    project_name: str
    env_files: tuple[str, ...]
    service: str
    profile: str


def _at(directory: str, name: str) -> str:
    """배포 디렉터리 기준의 절대 경로.

    상대 경로를 그대로 넘기면 **부르는 프로세스의 작업 디렉터리**에서 풀린다. 작업 디렉터리를
    옮기지 않으므로(머리말) 그 자리는 `/`이고, 거기에는 환경파일도 묶음 파일도 없다 — 더
    나쁘게는 같은 이름의 다른 파일이 있으면 그것으로 돈다.

    이미 절대 경로인 값은 그대로 둔다. 배선이 기계에 맞춰 절대 경로를 넘기는 날 경로가 두 번
    이어 붙는 것을 막는다.
    """
    if name.startswith("/"):
        return name
    return f"{directory.rstrip('/')}/{name}"


def _compose_argv(target: ComposeTarget) -> list[str]:
    """그 묶음을 가리키는 `docker compose` 호출의 앞부분.

    **`sudo`가 맨 앞이고, 디렉터리를 만지는 토큰은 전부 그 뒤에 온다.** 비특권 셸이 닫힌
    디렉터리를 들여다보는 순간 거절되기 때문이다(머리말 — 그 거절이 색인 회차 아홉 번을 전부
    실패시켰다). 묶음 파일의 `env_file:` 상대 경로는 compose가 **묶음 파일의 디렉터리**를
    기준으로 풀므로, 절대 경로로 가리키기만 하면 그쪽도 root가 읽는다.
    """
    argv = ["sudo", "docker", "compose"]
    for name in target.env_files:
        argv += ["--env-file", _at(target.directory, name)]
    argv += [
        "-f",
        _at(target.directory, target.compose_file),
        "-p",
        target.project_name,
        "--profile",
        target.profile,
    ]
    return argv


def build_index_argv(
    target: ComposeTarget, *, max_new_per_day: int, trace_id: str = ""
) -> list[str]:
    """색인 한 회차를 띄우는 명령 — **인자 목록**으로 돌려준다.

    셸 한 줄이 아니라 목록인 이유: 보낼 모양을 검사하고 인용하는 울타리가 목록을 받는다
    (`scripts/orchestration/remote.py`). 문자열을 직접 만들어 넘기던 때에는 그 울타리를
    지나지 않았고, 그래서 금지 글자인 `&`가 섞인 명령(`cd ... && ...`)이 그대로 나갔다.

    **`cd`를 쓰지 않는다.** 원격 접속은 부르는 쪽 신원에서 파생된 사용자로 들어가고 배포
    디렉터리의 부모가 그 사용자에게 닫혀 있어 `cd`가 거절된다 — 그 거절 하나가 색인 회차
    아홉 번을 전부 실패시켰다(머리말). 디렉터리를 만지는 일은 `sudo` 뒤의 인자로만 들어간다.

    `--rm`: 회차마다 컨테이너가 남으면 기계의 디스크를 먹는다.
    `--no-deps`: 저장소와 API는 이미 떠 있다. 함께 띄우려 하면 이미 뜬 것을 다시 만든다.

    추적 식별자를 **환경으로 넣는다**: 그래야 그 컨테이너가 남기는 로그와 감사 기록이 이 회차와
    같은 글자를 적는다. 그 글자가 없으면 알림을 보고 기계에 들어가도 **어느 줄이 이 회차의
    것인지** 가릴 수 없다 — 회차가 겹치면 시각으로 맞추는 짐작이 틀린다.
    """
    marker = list(docker_env_args(trace_id)) if trace_id else []
    return [
        *_compose_argv(target),
        "run",
        "--rm",
        "--no-deps",
        *marker,
        target.service,
        *SYNC_ENTRYPOINT,
        BUDGET_FLAG,
        str(max_new_per_day),
    ]


def build_index_command(
    host: RemoteHost, target: ComposeTarget, *, max_new_per_day: int, trace_id: str = ""
) -> list[str]:
    """색인 한 회차의 전체 명령.

    수집 경로와 **같은 길**을 쓴다(`wherever()`) — 울타리를 지나고, 기계 이름이 비면 이 기계에서
    그대로 돈다. 색인만 그 길 밖에 있었던 것이 `&&`가 섞인 명령이 나간 조건이었다.
    """
    return wherever(
        host, build_index_argv(target, max_new_per_day=max_new_per_day, trace_id=trace_id)
    )


def build_worker_argv(target: ComposeTarget, *, running: bool) -> list[str]:
    """상시 색인 워커를 멈추거나 켜는 명령 — **인자 목록**으로 돌려준다.

    ## 왜 이것이 필요한가

    전수 색인과 상시 워커가 같은 세대를 동시에 쓰면 저장소 잠금이 뒤쪽을 거절한다. 사고가
    나지는 않지만 **전수 색인이 거절당한 채로 "했다"고 믿는 상태**가 된다.

    켜는 쪽이 더 중요하다 — 다시 켜는 것을 잊으면 **색인이 조용히 멈춘다.** 아무것도 실패하지
    않고, 수집은 계속 돌고, 검색 결과만 점점 낡는다. 손으로 할 때 가장 잊기 쉬운 자리다.

    **`cd`를 쓰지 않는다.** 이 명령도 같은 벽을 만난다 — 비특권 사용자로 들어가 배포 디렉터리로
    들어가려 하면 거절되고, 그 거절이 색인 회차 아홉 번을 전부 실패시킨 사유였다(머리말).
    그래서 디렉터리는 `sudo` 뒤의 절대 경로 인자로만 등장한다.
    """
    if running:
        # `--no-deps`: 저장소와 API는 이미 떠 있다. 함께 띄우려 하면 이미 뜬 것을 다시 만든다.
        return [*_compose_argv(target), "up", "-d", "--no-deps", target.service]
    return [*_compose_argv(target), "stop", target.service]


def set_worker(
    host: RemoteHost, target: ComposeTarget, *, running: bool, runner: Runner = run_subprocess
) -> CommandResult:
    """상시 색인 워커를 멈추거나 켠다."""
    return runner(wherever(host, build_worker_argv(target, running=running)))


def build_reindex_argv(
    target: ComposeTarget,
    *,
    max_new_chunks: int,
    batch_limit: int,
    variant: str = "",
    generation: str = "",
    trace_id: str = "",
) -> list[str]:
    """전수 색인을 띄우는 명령 — **인자 목록**으로 돌려준다.

    **전수 배치를 위해 만들어진 서비스 정의를 쓴다.** 그 정의는 메모리 상한과 원장 접속 기본값이
    그 일에 맞춰져 있다. 처음에는 증분용 정의를 빌려 썼는데("서비스를 따로 두면 두 곳에서
    관리된다"는 이유였다), 그 판단은 **이미 있는 정의를 못 본** 것이었다. 어느 서비스를 쓸지는
    배선이 넘긴다.

    ## 왜 조합과 세대를 받는가

    자르는 방식이 다른 조합은 **벡터가 다르다** — 같은 세대에 섞으면 저장된 벡터와 질의 벡터가
    같은 공간에 있지 않다. 그래서 그런 조합을 시험하려면 그 조합으로 만든 **새 세대**가 있어야
    하고, 그 세대를 만드는 일이 이 회차다.

    배치는 그 둘을 **설정에서** 읽으므로(`SEARCH_VARIANT`, `SEARCH_INDEX_GENERATION`) 명령줄
    플래그가 아니라 환경 덮어쓰기로 넘긴다. 비워 두면 그 기계의 설정이 그대로 쓰인다 — 운영
    세대를 다시 만드는 평범한 쓰임이 그쪽이다.

    **빈 값을 여기서 가릴 수 있는 것은 부르는 쪽이 실제 값을 들고 있을 때뿐이다.** 렌더링으로
    값을 끼우는 쪽(전수 색인 DAG)은 여기에 템플릿 글자를 넘기고, 그 글자는 **늘 참**이라 이
    판단을 통과한다. 그래서 그 경로에서 빈 값을 막는 일은 회차 쪽에 있다
    (`round_choice_refusal`) — 거기서 막지 않으면 `-e SEARCH_INDEX_GENERATION=`이 그 기계의
    세대 이름을 지우고, 이름 없는 세대를 만든 회차가 초록으로 끝난다.

    **만들기만 하고 전환하지 않는다.** 검색이 어느 세대를 보는지는 그 기계의 설정이고, 그것을
    바꾸는 일은 사람이 한다 — 시험용으로 만든 세대가 만들어지자마자 운영 검색에 서면, 비교를
    하려고 돌린 회차가 운영을 바꿔 버린다.

    **`cd`를 쓰지 않는다.** 이 명령이 닿는 디렉터리도 접속 신원에 닫혀 있어 `cd`가 거절된다 —
    증분 색인이 그 사유로 아홉 회차를 전부 실패시켰다(머리말). 디렉터리는 `sudo` 뒤의 절대
    경로 인자로만 등장한다.
    """
    overrides: list[str] = []
    if trace_id:
        overrides += list(docker_env_args(trace_id))
    if variant:
        overrides += ["-e", f"SEARCH_VARIANT={variant}"]
    if generation:
        overrides += ["-e", f"SEARCH_INDEX_GENERATION={generation}"]
    return [
        *_compose_argv(target),
        "run",
        "--rm",
        "--no-deps",
        *overrides,
        target.service,
        *REINDEX_ENTRYPOINT,
        BATCH_FLAG,
        str(batch_limit),
        REINDEX_BUDGET_FLAG,
        str(max_new_chunks),
    ]


def round_choice_refusal(variant: str, generation: str) -> str:
    """전수 색인 회차가 고른 조합·세대를 받아들일 수 없는 이유. 없으면 빈 문자열.

    ## 왜 회차가 값을 반드시 받아야 하는가

    이 명령은 조합·세대를 **환경 덮어쓰기**로 넘기고, 회차마다 바뀌는 값은 렌더링으로 끼운다.
    렌더링 전에는 그 자리에 템플릿 글자가 있어 **비었는지 알 수 없고**, 그래서 명령을 만드는
    쪽은 덮어쓰기를 늘 붙인다. 회차가 그 값을 비워 두면 렌더링 결과가
    `-e SEARCH_INDEX_GENERATION=`이 되어 **그 기계의 세대 이름을 빈 값으로 덮는다.**

    그 상태는 조용하다: 설정의 기본 세대 이름이 대신 쓰이므로 회차는 성공으로 끝나고, 운영
    세대는 다시 만들어지지 않은 채 **엉뚱한 이름의 세대**가 하나 생긴다.

    빈 값을 배치 쪽에서 무시하게 하는 길은 이 문제를 풀지 못한다 — 덮어쓰기가 이미 그 기계의
    값을 가렸으므로, 무시한 뒤 남는 것은 그 기계의 설정이 아니라 **코드의 기본값**이다.
    그래서 "안 넘기면 알아서 기본값을 쓰는" 편의를 두지 않고 그 자리에서 거절한다.
    """
    missing = [
        name for name, value in (("조합", variant), ("세대", generation)) if not value.strip()
    ]
    if not missing:
        return ""
    return (
        f"회차가 {'과 '.join(missing)}를 받지 않았다 — 빈 값으로 넘기면 그 기계의 설정을 "
        f"빈 값으로 덮고, 운영 세대가 아닌 이름 없는 세대를 만든 회차가 초록으로 끝난다. "
        f"지금 그 기계가 쓰는 조합·세대 이름을 회차 설정에 적어 다시 돌릴 것"
    )


@dataclass(frozen=True)
class ReindexOutcome:
    """전수 색인 결과."""

    exit_code: int
    output: str
    #: 돌린 셸 명령과 표준 오류 — 실패했을 때 알림 첨부를 만드는 재료다.
    command: str = ""
    stderr: str = ""

    def as_record(self) -> dict[str, object]:
        # 출력을 결과에 담는다 — 전수 색인은 한 번 돌리는 작업이라, 무엇이 나왔는지가 그
        # 회차의 유일한 기록이다. 버리면 "했다"만 남는다.
        return {
            "exit_code": self.exit_code,
            "output": self.output[-MAX_RECORDED_OUTPUT:],
            "command": self.command,
            "stderr": self.stderr[-MAX_FAILURE_OUTPUT:],
        }


#: 결과에 담는 출력의 길이 상한. 작업 사이로 넘어가는 값이라 끝없이 키울 수 없다.
MAX_RECORDED_OUTPUT: Final = 4000

#: **실패한** 회차의 출력에 쓰는 상한. 성공한 회차보다 넉넉히 둔다 — 역추적 하나가 수십 줄이고,
#: 거기서 잘린 자리가 하필 원인일 수 있다. 이 값은 알림 첨부로 그대로 나가는 글의 크기이기도
#: 하다(`scripts/orchestration/diagnostics.py`의 상한보다 작아야 의미가 있다).
MAX_FAILURE_OUTPUT: Final = 20_000


def reindex_all(
    host: RemoteHost,
    target: ComposeTarget,
    *,
    max_new_chunks: int,
    batch_limit: int,
    trace_id: str = "",
    runner: Runner = run_subprocess,
) -> ReindexOutcome:
    """세대 하나를 처음부터 다시 색인한다."""
    command = wherever(
        host,
        build_reindex_argv(
            target, max_new_chunks=max_new_chunks, batch_limit=batch_limit, trace_id=trace_id
        ),
    )
    result = runner(command)
    return ReindexOutcome(
        exit_code=result.exit_code,
        output=result.stdout + result.stderr,
        command=" ".join(command),
        stderr=result.stderr,
    )


def parse_summary(result: CommandResult) -> dict[str, int]:
    """회차가 내놓은 요약을 읽는다.

    출력의 **마지막 JSON 줄**을 읽는다. 진입점이 쓰는 기계에서 다른 줄(경고·권한 안내)이 함께
    나올 수 있고, 실제로 읽기 전용 원장 계정이 기동 때 권한 경고를 남긴다. 첫 줄을 읽으면
    그 경고를 요약으로 착각한다.

    읽을 수 없으면 **빈 요약으로 돌려주지 않는다.** 그러면 "아무 변경도 없었다"와 "회차가
    요약을 내놓지 못했다"가 같은 모양이 되고, 뒤쪽은 실패인데 화면이 초록이 된다.
    """
    for line in reversed(result.stdout.splitlines()):
        text = line.strip()
        if not text.startswith("{"):
            continue
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            continue
        missing = [key for key in SUMMARY_KEYS if not isinstance(parsed.get(key), int)]
        if missing:
            raise MalformedSummary(f"요약에 빠진 수치가 있다: {', '.join(missing)}")
        return {key: int(parsed[key]) for key in SUMMARY_KEYS}
    # 사유에 **마지막 출력을 함께 적는다.** 이 예외는 작업을 죽이고, 죽은 작업의 알림에는
    # 역추적만 실린다 — 역추적은 "요약을 못 읽었다"까지만 말하고 왜 못 읽었는지는 출력에만
    # 있다. 그것을 적지 않으면 또 기계에 접속해야 한다.
    raise MalformedSummary(
        "회차가 요약을 내놓지 않았다 — 마지막 출력: "
        + " / ".join(
            [
                line.strip()
                for line in (result.stderr or result.stdout).splitlines()
                if line.strip()
            ][-3:]
        )
    )


def is_drained(summary: dict[str, int]) -> bool:
    """더 돌릴 것이 없는가.

    한 회차가 처리하는 건수에 상한이 있어 한 번으로는 큐가 비지 않는다. 받은 변경도, 끝낸
    작업도, 실패한 작업도 없을 때가 비었을 때다 — 실패한 작업은 다음 시도 시각이 미래로
    밀리므로 이 창에서 사라지고, 그래서 이 판정이 끝없이 돌지 않는다.

    **미뤄진 작업이 있으면 비지 않았다.** 한도에 걸려 미뤄진 것은 실패도 완료도 아니어서 다른
    수치가 모두 0이 되는데, 그것을 "비었다"로 읽으면 큐가 그대로인데 회차가 초록으로 끝난다.
    다만 더 돌려도 같은 한도에 걸리므로 **반복은 멈추고** 경고로 남긴다.
    """
    return not any(summary[key] for key in ("received", "done", "failed", "deferred"))


def _add(total: dict[str, int], summary: dict[str, int]) -> None:
    for key in SUMMARY_KEYS:
        total[key] += summary[key]


@dataclass(frozen=True)
class DrainOutcome:
    """회차를 반복해 돌린 결과."""

    summary: dict[str, int]
    passes: int
    exhausted: bool
    exit_code: int
    #: 실패한 회차가 남긴 두 출력과 그 명령.
    #:
    #: ## 왜 결과에 담는가
    #:
    #: 담지 않던 때에는 알림이 "색인 실행이 종료 코드 1로 끝났다"만 말할 수 있었다. 그 글로는
    #: 고칠 곳을 알 수 없어 사람이 그 기계에 접속해 로그를 뒤져야 했다 — **증거는 이미 이 함수의
    #: 손에 들어왔는데 버리고 있었다.** 컨테이너 안에서 터진 역추적이 표준 오류에 통째로 들어
    #: 있고, 그것이 알림에 실려야 하는 바로 그 내용이다.
    #:
    #: 성공한 회차에는 비워 둔다: 작업 사이로 넘어가는 값이라 끝없이 키울 수 없고, 성공한
    #: 회차의 출력은 요약 수치가 이미 말해 준다.
    command: str = ""
    stdout: str = ""
    stderr: str = ""

    def as_record(self) -> dict[str, object]:
        return {
            **self.summary,
            "passes": self.passes,
            "exhausted": self.exhausted,
            "exit_code": self.exit_code,
            "command": self.command,
            "stdout": self.stdout[-MAX_FAILURE_OUTPUT:],
            "stderr": self.stderr[-MAX_FAILURE_OUTPUT:],
        }


def drain_index(
    host: RemoteHost,
    target: ComposeTarget,
    *,
    max_new_per_day: int,
    max_passes: int,
    trace_id: str = "",
    runner: Runner = run_subprocess,
) -> DrainOutcome:
    """큐가 빌 때까지 회차를 돌린다.

    `max_passes`로 상한을 두는 이유: 변경이 계속 들어오면 이 작업이 끝나지 않는다. 끝나지
    않는 작업은 다음 회차를 막고, 막힌 것이 **실패로 보이지 않아** 알아채기 더 어렵다.
    상한에 닿은 것은 실패가 아니라 "남은 것이 있다"이므로 결과에 그대로 적어 돌려준다.
    """
    if max_passes < 1:
        raise ValueError("max_passes는 1 이상이어야 한다")
    total = dict.fromkeys(SUMMARY_KEYS, 0)
    command = build_index_command(host, target, max_new_per_day=max_new_per_day, trace_id=trace_id)
    passes = 0
    for _ in range(max_passes):
        result = runner(command)
        passes += 1
        if result.exit_code != 0:
            # 실행 자체가 실패했다. 요약을 읽을 수 있으면 거기까지의 수치를 살려 둔다 —
            # 몇 건을 처리한 뒤 끊긴 것과 한 건도 못 한 것은 다른 상황이다.
            try:
                _add(total, parse_summary(result))
            except MalformedSummary:
                pass
            # 두 출력을 **그대로** 들고 나간다 — 판정하는 자리가 이것으로 알림 첨부를 만든다.
            return DrainOutcome(
                summary=total,
                passes=passes,
                exhausted=False,
                exit_code=result.exit_code,
                command=" ".join(command),
                stdout=result.stdout,
                stderr=result.stderr,
            )
        summary = parse_summary(result)
        _add(total, summary)
        if summary["deferred"]:
            # 더 돌려도 같은 한도에 걸린다 — 반복을 멈추되 **비었다고 말하지 않는다.**
            return DrainOutcome(summary=total, passes=passes, exhausted=True, exit_code=0)
        if is_drained(summary):
            return DrainOutcome(summary=total, passes=passes, exhausted=False, exit_code=0)
    return DrainOutcome(summary=total, passes=passes, exhausted=True, exit_code=0)


def index_failure_reason(record: dict[str, object]) -> str:
    """이 회차를 실패로 볼 이유. 없으면 빈 문자열.

    실패한 작업이 있으면 **빨간불이 되어야 한다.** 색인은 실패해도 작업 상태 테이블에 남고
    다음 시도가 예약되므로 그 자체로는 아무것도 멈추지 않는다 — 그래서 아무도 보지 않으면
    같은 공고가 조용히 포기 상태까지 간다. 수집에서 겪은 것과 같은 부류다.
    """
    exit_code = record.get("exit_code")
    if exit_code:
        return f"색인 실행이 종료 코드 {exit_code}로 끝났다"
    failed = record.get("failed")
    if isinstance(failed, int) and failed:
        return f"색인에서 {failed}건이 실패했다 — 실패 단계는 작업 이력 테이블에 남는다"
    return ""


def worker_failure_reason(result: CommandResult, *, running: bool) -> str:
    """워커를 멈추거나 켜지 못한 이유. 없으면 빈 문자열.

    켜지 못한 쪽이 더 나쁘다 — 워커가 꺼진 상태로 남으면 **색인이 조용히 멈춘다.** 아무것도
    실패하지 않고, 수집은 계속 돌고, 검색 결과만 점점 낡는다.
    """
    if result.exit_code == 0:
        return ""
    if running:
        return (
            f"색인 워커를 다시 켜지 못했다(종료 코드 {result.exit_code}) — "
            f"꺼진 채로 두면 색인이 조용히 멈춘다"
        )
    return (
        f"색인 워커를 멈추지 못했다(종료 코드 {result.exit_code}) — "
        f"멈추지 않은 채로 전수 색인을 돌리면 저장소 잠금에 거절당한다"
    )


def reindex_failure_reason(record: dict[str, object]) -> str:
    """전수 색인을 실패로 볼 이유. 없으면 빈 문자열."""
    exit_code = record.get("exit_code")
    if exit_code:
        return f"전수 색인이 종료 코드 {exit_code}로 끝났다"
    return ""


def abandonment_reason(record: dict[str, object]) -> str:
    """사람이 손대야 하는 것. **회차를 실패로 바꾸지는 않는다.**

    포기한 작업은 다시 집어 들지 않는다 — 기다려도, 더 돌려도 저절로 색인되지 않는다. 그래서
    `pending_reason`과 성격이 다르다: 저쪽은 "다음 회차가 이어서 한다"이고, 이쪽은 **"아무도
    하지 않는다"**다. 그 상태를 읽는 곳이 하나도 없어서, 포기된 공고는 영구히 미색인으로 남고
    회차는 초록으로 끝났다.

    **실패로 올리지 않는 이유**: 포기한 작업 수는 저절로 줄지 않는다. 실패로 바꾸면 그 뒤의
    모든 회차가 영구히 빨간불이 되고, 그러면 그 빨간불은 **새로 생긴 문제를 더 이상 알려주지
    못한다.**
    """
    abandoned = record.get("abandoned")
    if isinstance(abandoned, int) and abandoned:
        return (
            f"{abandoned}건을 포기했다 — 다시 시도하지 않으므로 그 공고는 색인되지 않는다. "
            f"실패 기록(rag_sync_failures)에서 사유를 보고 사람이 손대야 한다"
        )
    return ""


def pending_reason(record: dict[str, object]) -> str:
    """경고로 남길 이유. 실패는 아니지만 사람이 알아야 하는 것.

    미뤄진 작업과 회차 상한을 가른다 — 손 쓸 곳이 다르다. 앞쪽은 하루 예산을 올리거나 기다리는
    일이고, 뒤쪽은 회차 상한이나 한 회차의 처리량을 올리는 일이다. 뭉쳐 두면 "큐에 남았다"만
    남고 **무엇을 고쳐야 하는지가 사라진다.**
    """
    deferred = record.get("deferred")
    if isinstance(deferred, int) and deferred:
        return (
            f"하루 임베딩 예산에 걸려 {deferred}건이 미뤄졌다 — 큐에 남은 변경이 있고, "
            f"더 돌려도 같은 한도에 걸린다"
        )
    if record.get("exhausted"):
        return f"회차 상한 {record.get('passes')}회에 닿았다 — 큐에 남은 변경이 있다"
    return ""


def _report_from(record: dict[str, object], *, context: tuple[str, ...]) -> IncidentReport:
    """기록에 담긴 명령과 두 출력을 보고로 바꾼다."""
    return command_report(
        command=str(record.get("command", "") or "(명령을 기록하지 않았다)"),
        # 작업 사이로 넘어온 값은 타입이 지워진 채 온다. **모양이 어긋난 종료 코드를 0으로
        # 바꾸지 않는다** — 0은 "성공"이라는 뜻이고, 그러면 실패 보고가 성공을 적는다.
        exit_code=code if isinstance(code := record.get("exit_code"), int) else -1,
        stdout=str(record.get("stdout", "") or record.get("output", "") or ""),
        stderr=str(record.get("stderr", "") or ""),
        context=context,
    )


def index_failure_report(
    record: dict[str, object], *, context: tuple[str, ...] = ()
) -> IncidentReport | None:
    """색인 회차의 실패를 보고로 바꾼다. 실행이 끝까지 돌았으면 `None`.

    종료 코드가 0인 실패(몇 건이 실패한 회차)에는 보고를 만들지 않는다 — 그 사유는 수치로 이미
    설명되고, 건별 실패 단계는 작업 이력 테이블이 들고 있다. 여기서 만들 보고는 **실행 자체가
    끝내지 못한** 경우의 증거다.
    """
    if not record.get("exit_code"):
        return None
    return _report_from(record, context=context)


def reindex_failure_report(
    record: dict[str, object], *, context: tuple[str, ...] = ()
) -> IncidentReport | None:
    """전수 색인의 실패를 보고로 바꾼다. 성공이면 `None`."""
    if not record.get("exit_code"):
        return None
    return _report_from(record, context=context)
