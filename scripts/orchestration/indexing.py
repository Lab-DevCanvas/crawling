"""
색인을 **벡터 저장소가 있는 기계에서** 한 회차씩 돌린다.

## 왜 원격 실행이 선택이 아니라 강제인가

벡터 저장소는 관리형 데이터베이스가 아니라 색인 기계 안의 컨테이너이고, 데이터는 그 기계의
디스크 볼륨에 있다. 접속 주소의 호스트 이름은 **컨테이너 묶음 안에서만 풀리는 이름**이고
포트를 밖으로 내보내지 않는다 — 그 묶음 밖에서는 주소 자체가 존재하지 않는다.

그래서 색인은 **그 기계에서, 그 묶음 안에서** 돌아야 한다. 오케스트레이터가 다른 기계에 있는
한 원격 실행 수단이 필요하고, 그것은 구성 취향이 아니라 저장소의 위치가 정한 결과다.

## 왜 한 번만 돌리고 끝내는가

상시 워커가 짧은 주기로 큐를 보는 방식은 **"지금 색인이 돌고 있나"를 밖에서 알 수 없다** —
컨테이너가 살아 있다는 것만 보인다. 한 회차씩 돌리면 회차마다 시작·끝·결과가 남는다. 진입점이
이미 한 회차 모드와 요약 출력을 가지고 있어 새로 만들 것이 없다.

그 워커는 지금 없다 — 배포가 내린다. 그래서 이 모듈의 워커 제어 함수들(`build_worker_argv`·
`set_worker`·`worker_failure_reason`)을 **지금 부르는 배선이 없다.** 남겨 두는 이유는 각 함수의
머리말에 적혀 있다(되돌리는 길).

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
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from scripts.orchestration.containers import (
    CommandResult,
    ContainerSpec,
    Runner,
    refresh_activity_cache,
    run_subprocess,
)
from scripts.orchestration.diagnostics import (
    NEWLINE,
    IncidentReport,
    command_report,
    failure_lines,
    reason_report,
)
from scripts.orchestration.remote import RemoteHost, wherever
from scripts.orchestration.trace import docker_env_args

#: 이 파일은 `<저장소>/scripts/orchestration/`에 있다.
CRAWLING_ROOT: Final = Path(__file__).resolve().parents[2]

#: 조합 선언. **이 환경에서도 읽을 수 있다** — 표준 라이브러리로 읽고, 배포가 이 폴더를
#: 오케스트레이터 기계에 함께 올린다. 선언의 뜻과 검증은 `src/shared/config/variants.py`가
#: 소유하고, 여기서는 **기본 조합의 이름 하나**만 꺼낸다.
VARIANTS_DECLARATION: Final = CRAWLING_ROOT / "pipelines" / "variants.toml"

#: 그 기계가 지금 쓰는 조합·세대를 읽는 진입점. 그 묶음 안에서 돈다.
CHOICE_ENTRYPOINT: Final = ("python", "scripts/print_search_choice.py")

#: 그 진입점이 내놓는 한 줄 JSON의 칸 이름. 읽는 쪽과 쓰는 쪽이 같아야 한다.
CHOICE_KEYS: Final = ("variant", "generation")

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
#: 회차 요약이 반드시 싣는 수치. 빠지면 요약을 **거절한다** — 조용한 기본값을 두면 그 수치가
#: 0으로 읽히고, `abandoned`에서 그것이 "포기가 없었다"로 보였다(아래).
#:
#: `abandoned`가 늦게 들어온 이유를 적어 둔다: 이 목록에 없는 키는 `parse_summary`가 통째로
#: 버렸고, 그래서 **포기 알림이 한 번도 울리지 않았다.** 회차를 세는 쪽은 그 수치를 제대로
#: 올리고 있었는데 배선이 그것을 읽기 전에 버렸다. 키를 더할 때 이 목록에 넣지 않으면 같은
#: 일이 다시 일어난다.
SUMMARY_KEYS: Final = (
    "received",
    "done",
    "failed",
    "embedded",
    "reused",
    "skipped_closed",
    "cache_hits",
    "cache_misses",
    "deferred",
    "abandoned",
)


class MalformedSummary(ValueError):
    """회차가 요약을 내놓지 않았거나 읽을 수 없는 모양으로 내놓았다.

    **같은 이름의 예외가 `scripts/record_pipeline_run.py`에도 있다.** 둘은 다른 요약을 읽고 다른
    환경에서 산다 — 이쪽은 오케스트레이터 환경에서 색인 회차의 출력을, 저쪽은 컨테이너 안에서
    수집 요약을 읽는다. 환경이 갈려 한 벌로 묶을 수 없으므로 두 벌이지만, 이름이 같아 한쪽을
    잡는 `except`가 다른 쪽을 잡는다고 믿기 쉽다. 서로를 가리키는 이 주석이 그 함정의 표시다.
    """


@dataclass(frozen=True)
class ComposeTarget:
    """그 기계에서 색인 컨테이너를 띄우는 데 필요한 것."""

    directory: str
    compose_file: str
    project_name: str
    env_files: tuple[str, ...]
    service: str
    profile: str


def declared_default_variant(path: Path | None = None) -> str:
    """선언이 정한 **기본 조합의 이름.**

    이 이름이 필요한 자리는 하나다: 그 기계의 `SEARCH_VARIANT`가 비어 읽혔을 때. 빈 값은
    "선언 기본 조합"을 뜻하지만 그대로 넘기면 덮어쓰기가 비고, 회차 로그에도 무엇으로 돌았는지가
    남지 않는다.

    선언을 **읽기만 한다.** 단계별로 무엇을 끼우는지의 판정은 `src/shared/config/variants.py`가
    소유한다 — 이 환경은 그 모듈을 불러올 수 없어 같은 일을 두 벌 만들 수는 없지만, 꺼내는 것을
    이름 하나로 줄여 두면 두 벌이 어긋날 자리도 그만큼 줄어든다.

    읽지 못하면 빈 문자열을 돌려준다 — 그 결과로 회차가 거절되고(`resolve_round_choice`),
    거절은 조용히 엉뚱한 조합으로 도는 것보다 낫다.
    """
    source = path or VARIANTS_DECLARATION
    try:
        raw = tomllib.loads(source.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return ""
    default = raw.get("default")
    return default.strip() if isinstance(default, str) else ""


def _last_lines(result: CommandResult, keep: int = 3) -> str:
    """실패 사유에 함께 적는 마지막 출력.

    적지 않으면 사유가 "읽지 못했다"까지만 말하고 왜 못 읽었는지는 그 기계에만 남는다 —
    그러면 사람이 또 접속해야 한다.
    """
    lines = [line.strip() for line in (result.stderr or result.stdout).splitlines() if line.strip()]
    return " / ".join(lines[-keep:])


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


def refresh_home(
    host: RemoteHost,
    target: ComposeTarget,
    *,
    spec: ContainerSpec,
    trace_id: str,
    runner: Runner = run_subprocess,
) -> None:
    """사전 계산 실패도 공개 캐시 교체 후 Airflow 재시도를 요청한다."""
    try:
        matrix = prepare_home_scores(host, target, trace_id=trace_id, runner=runner)
    except Exception:
        refresh_activity_cache(spec, trace_id=trace_id, runner=runner)
        raise
    refresh_activity_cache(spec, matrix=matrix, trace_id=trace_id, runner=runner)


def prepare_home_scores(
    host: RemoteHost, target: ComposeTarget, *, trace_id: str, runner: Runner = run_subprocess
) -> str:
    """공개 후보의 점수만 전달한다. 계정 데이터는 색인 기계에 보내지 않는다."""
    args = [
        *_compose_argv(target),
        "run",
        "--rm",
        "--no-deps",
        *docker_env_args(trace_id),
        target.service,
        "python",
        "-m",
        "scripts.prepare_home_scores",
    ]
    result = runner(wherever(host, args))
    for line in result.stdout.splitlines():
        if not result.exit_code and line.startswith("HOME_MATRIX="):
            value = line.removeprefix("HOME_MATRIX=")
            if 0 < len(value) < 90000 and all(
                c.isascii() and (c.isalnum() or c in "_=-") for c in value
            ):
                return value
    raise RuntimeError("home score preparation failed")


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

    ## 지금 이 명령을 보내는 배선은 없다

    색인을 깨우는 자리가 수집 회차에 매달린 DAG로 옮겨져 **그 워커가 없다**(배포가 내린다).
    어느 DAG도 `set_worker`를 부르지 않고, 그 사실은
    `tests/unit/test_variant_round_contract.py`가 고정한다.

    그래도 남겨 두는 이유는 **되돌림**이다. 색인을 상시 워커로 되돌리는 길이 운영 문서에 적혀
    있고(`docs/airflow-operations.md`의 "되돌리기"), 그 길을 쓸 때 이 명령의 모양이 맞아야
    한다. 지우면 되돌릴 사람이 그 명령을 다시 지어야 하고, 다시 지은 명령은 아래의 `cd` 함정을
    또 밟는다. 색인 명령들이 같은 머리말을 쓰는지 보는 검사기도 이 빌더를 함께 본다
    (`scripts/checks/index_parity.py`의 신원 축).

    ## 켜는 쪽과 멈추는 쪽이 왜 다른 명령이어야 하는가

    같은 명령이면 둘이 구별되지 않고, 되돌림이 아무것도 하지 않는다. 그리고 켜는 쪽이 더
    중요하다 — 켜지 못한 채로 두면 **색인이 조용히 멈춘다.** 아무것도 실패하지 않고, 수집은
    계속 돌고, 검색 결과만 점점 낡는다.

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
    """상시 색인 워커를 멈추거나 켠다 — **지금 이것을 부르는 배선은 없다**(`build_worker_argv`)."""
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

    **빈 덮어쓰기를 보내지 않는다.** 빈 값으로 덮으면 그 기계의 설정이 가려지고, 가려진 자리에서
    배치가 읽는 것은 그 기계의 값이 아니라 **코드 기본값**이다 — 운영 세대는 다시 만들어지지 않은
    채 이름 없는 세대가 하나 생기고 회차는 초록으로 끝난다.

    렌더링으로 값을 끼우는 쪽(전수 색인 DAG)은 여기에 템플릿 글자를 넘기므로, 비었는지를 이
    자리에서는 알 수 없다. 그래서 **값을 채우는 일이 회차 쪽에 있다**(`round_choice`) — 회차
    설정이 비면 그 기계가 지금 쓰는 값을 읽어 채우고, 읽지 못하면 거절한다. 이 빌더에 들어오는
    두 값은 그래서 **결코 비지 않는다.**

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


class RoundChoiceUnresolved(RuntimeError):
    """이 회차가 쓸 조합·세대를 정할 수 없다.

    예외로 올리는 이유: 정하지 못한 채 넘어가면 **빈 덮어쓰기**가 나가고, 그것이 그 기계의
    설정을 가려 코드 기본값의 세대를 만든다 — 회차는 초록으로 끝나고 운영 세대는 그대로 낡는다.
    멈추는 쪽이 낫다.
    """


def build_choice_argv(target: ComposeTarget) -> list[str]:
    """그 기계가 **지금 쓰는** 조합·세대를 읽는 명령 — **인자 목록**으로 돌려준다.

    전수 색인과 **같은 묶음·같은 서비스**로 읽는다. 다른 자리에서 읽으면 거기 설정이 달라도
    아무것도 실패하지 않고, 회차는 "그 기계의 값"이라고 믿으며 다른 값으로 돈다.

    설정의 단일 진입점을 지나는 진입점을 따로 둔 이유(`scripts/print_search_choice.py`):
    한 줄 프로그램(`python -c`)으로 읽으면 그 줄에 `;`가 필요하고, 그 글자는 원격으로 보내는
    울타리가 거절한다 — 울타리를 비켜 가는 길을 내는 대신 진입점을 둔다.

    **`cd`를 쓰지 않는다.** 이 명령도 같은 벽을 만난다(머리말) — 디렉터리는 `sudo` 뒤의 절대
    경로 인자로만 등장한다.
    """
    return [
        *_compose_argv(target),
        "run",
        "--rm",
        "--no-deps",
        target.service,
        *CHOICE_ENTRYPOINT,
    ]


def read_machine_choice(
    host: RemoteHost, target: ComposeTarget, *, runner: Runner = run_subprocess
) -> dict[str, str]:
    """그 기계가 지금 쓰는 조합·세대. 읽지 못하면 **올린다.**

    빈 표를 돌려주지 않는 이유: 그러면 "그 기계가 조합을 안 쓴다"와 "읽지 못했다"가 같은 모양이
    되고, 뒤쪽은 그대로 빈 덮어쓰기로 이어진다.
    """
    result = runner(wherever(host, build_choice_argv(target)))
    if result.exit_code != 0:
        raise RoundChoiceUnresolved(
            f"그 기계가 쓰는 조합·세대를 읽지 못했다(종료 코드 {result.exit_code}) — "
            f"마지막 출력: {_last_lines(result)}"
        )
    for line in reversed(result.stdout.splitlines()):
        text = line.strip()
        if not text.startswith("{"):
            continue
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            continue
        if not isinstance(parsed, dict):
            continue
        return {key: str(parsed.get(key, "")) for key in CHOICE_KEYS}
    raise RoundChoiceUnresolved(
        f"그 기계가 조합·세대를 한 줄 JSON으로 내놓지 않았다 — 마지막 출력: {_last_lines(result)}"
    )


def resolve_round_choice(
    variant: str, generation: str, machine: dict[str, str], default_variant: str
) -> dict[str, str]:
    """이 회차가 실제로 쓸 조합·세대. **두 값 중 어느 것도 비지 않는다.**

    ## 왜 거절이 아니라 해소인가

    전수 색인을 누르는 평범한 쓰임은 "지금 돌고 있는 그대로 다시 만든다"다. 그때 사람이 그
    기계의 조합·세대 이름을 외워 적게 하면, 적지 않은 회차가 거절되거나 — 더 나쁘게는 — 틀린
    이름을 적은 회차가 엉뚱한 세대를 만든다. 그래서 비어 있으면 **그 기계가 지금 쓰는 값**을
    기본값으로 삼는다.

    ## 그래도 조용한 기본값을 두지 않는다

    "안 넘기면 알아서 코드 기본값을 쓰는" 편의는 두지 않는다. 채우는 값의 출처는 그 기계이고,
    그 기계에서 읽지 못했으면 **거절한다** — 그때 넘어가면 빈 덮어쓰기가 나가고, 그것이 막으려던
    바로 그 상태(코드 기본값의 세대를 만든 초록 회차)를 만든다.

    ## 조합 이름이 비어 읽히는 경우

    그 기계의 `SEARCH_VARIANT`는 비어 있을 수 있고, 그 뜻은 "선언 기본 조합"이다. 그 이름은
    저장소가 알고 있으므로(`pipelines/variants.toml`의 `default`) 그 이름으로 해소한다 —
    빈 값을 그대로 넘기면 덮어쓰기가 비고, 회차 로그에도 무엇으로 돌았는지가 남지 않는다.
    세대는 저장소가 모르므로(기계에 매달린 값이다) 읽은 값만 쓴다.
    """
    chosen = {
        "variant": variant.strip() or machine.get("variant", "").strip() or default_variant.strip(),
        "generation": generation.strip() or machine.get("generation", "").strip(),
    }
    empty = sorted(name for name, value in chosen.items() if not value)
    if empty:
        raise RoundChoiceUnresolved(
            f"이 회차가 쓸 값을 정하지 못했다({', '.join(empty)}) — 회차 설정에도 없고 그 기계의 "
            f"설정에서도 읽히지 않았다. 빈 값으로 넘기면 그 기계의 설정을 가리고 코드 기본값의 "
            f"세대를 만든 회차가 초록으로 끝나므로, 정하지 못한 채로 돌리지 않는다. "
            f"그 기계가 쓰는 이름을 회차 설정에 적어 다시 돌릴 것"
        )
    return chosen


def round_choice(
    host: RemoteHost,
    target: ComposeTarget,
    *,
    variant: str,
    generation: str,
    runner: Runner = run_subprocess,
) -> dict[str, str]:
    """이 회차가 쓸 조합·세대를 정한다 — 회차 설정이 이기고, 비면 그 기계에서 읽는다.

    둘 다 설정에 있으면 그 기계를 **읽지 않는다**: 읽기도 컨테이너 하나를 띄우는 일이라,
    답이 이미 있을 때 그 비용과 실패 가능성을 더하지 않는다.
    """
    needs_machine = not variant.strip() or not generation.strip()
    machine = read_machine_choice(host, target, runner=runner) if needs_machine else {}
    return resolve_round_choice(variant, generation, machine, declared_default_variant())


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


def parse_summary(result: CommandResult) -> dict[str, object]:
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
        # 워커와 오케스트레이터 배포 사이에는 이전 요약도 들어온다.
        parsed.setdefault("skipped_closed", 0)
        parsed.setdefault("cache_hits", 0)
        parsed.setdefault("cache_misses", 0)
        missing = [key for key in SUMMARY_KEYS if not isinstance(parsed.get(key), int)]
        if missing:
            raise MalformedSummary(f"요약에 빠진 수치가 있다: {', '.join(missing)}")
        if not isinstance(parsed.get(FAILURE_KEY), list):
            raise MalformedSummary(f"요약에 실패 사유 표가 없다: {FAILURE_KEY}")
        # 포기 표가 **없는 것은 거절하지 않는다.** 요약을 내놓는 쪽은 다른 기계의 컨테이너이고
        # 두 기계는 따로 배포되므로, 오케스트레이터가 먼저 올라가는 창이 늘 있다. 거절하면 그
        # 창 동안 **모든 색인 회차가 죽는다**. 없으면 "포기 사유를 모른다"로 내려앉는 쪽이
        # 맞다 — 포기 **건수**는 수치로 오고 그 수치가 알림을 울리는 조건이므로, 사유를 몰라도
        # 포기가 조용해지지는 않는다.
        abandoned = parsed.get(ABANDONED_KEY)
        return {
            **{key: int(parsed[key]) for key in SUMMARY_KEYS},
            **{
                k: parsed[k]
                for k in ("vector_total", "vector_indexed")
                if type(parsed.get(k)) is int
            },
            # 수치가 아니라 표라 따로 싣는다. 버리면 사유가 배선에 닿지 못하고, 그것이
            # `abandoned`에서 이미 한 번 일어났다.
            FAILURE_KEY: parsed[FAILURE_KEY],
            TRUNCATED_KEY: int(parsed.get(TRUNCATED_KEY) or 0),
            ABANDONED_KEY: abandoned if isinstance(abandoned, list) else [],
            ABANDONED_TRUNCATED_KEY: int(parsed.get(ABANDONED_TRUNCATED_KEY) or 0),
        }
    # 사유에 **마지막 출력을 함께 적는다.** 이 예외는 작업을 죽이고, 죽은 작업의 알림에는
    # 역추적만 실린다 — 역추적은 "요약을 못 읽었다"까지만 말하고 왜 못 읽었는지는 출력에만
    # 있다. 그것을 적지 않으면 또 기계에 접속해야 한다.
    raise MalformedSummary(f"회차가 요약을 내놓지 않았다 — 마지막 출력: {_last_lines(result)}")


def _count(summary: dict[str, object], key: str) -> int:
    """요약의 수치 한 칸을 읽는다.

    요약에는 수치와 사유 표가 함께 실려 값의 종류가 하나가 아니다. 읽는 자리마다 변환을 적으면
    그 자리마다 "없으면 어떻게 되는가"가 달라진다 — 여기 한 곳에서만 답한다. 없으면 0이 아니라
    **거절한다**: 0으로 읽으면 빠진 수치가 "아무 일도 없었다"로 보이고, 그것이 `abandoned`에서
    이미 한 번 일어났다.
    """
    value = summary[key]
    if not isinstance(value, int):
        raise MalformedSummary(f"요약의 {key}가 수치가 아니다: {value!r}")
    return value


def is_drained(summary: dict[str, object]) -> bool:
    """더 돌릴 것이 없는가.

    한 회차가 처리하는 건수에 상한이 있어 한 번으로는 큐가 비지 않는다. 받은 변경도, 끝낸
    작업도, 실패한 작업도 없을 때가 비었을 때다 — 실패한 작업은 다음 시도 시각이 미래로
    밀리므로 이 창에서 사라지고, 그래서 이 판정이 끝없이 돌지 않는다.

    **미뤄진 작업이 있으면 비지 않았다.** 한도에 걸려 미뤄진 것은 실패도 완료도 아니어서 다른
    수치가 모두 0이 되는데, 그것을 "비었다"로 읽으면 큐가 그대로인데 회차가 초록으로 끝난다.
    예산 없이도 처리한 작업이 있으면 상한 안에서 다음 묶음을 확인한다.
    """
    return not any(_count(summary, key) for key in ("received", "done", "failed", "deferred"))


def _add(total: dict[str, object], summary: dict[str, object]) -> None:
    for key in SUMMARY_KEYS:
        total[key] = _count(total, key) + _count(summary, key)
    for name in ("vector_total", "vector_indexed"):
        total.pop(name, None)
        if name in summary:
            total[name] = summary[name]
    _merge_kinds(total, summary)


def _merge_kinds(total: dict[str, object], summary: dict[str, object]) -> None:
    """여러 회차의 사유 표를 하나로 합친다 — 회차 전체와 포기분 **둘 다**.

    한 회차가 큐를 다 비우지 못해 **여러 번 돌리므로**, 같은 종류가 회차마다 따로 나온다.
    이어 붙이면 종류 수가 회차 수만큼 늘어 선언한 최악 크기가 깨진다 — 그래서 한 회차 안에서와
    **같은 규칙**으로 다시 묶고 다시 자른다.

    두 표가 같은 함수를 지나게 한 이유: 합치는 규칙이 두 벌이 되면 두 표가 서로 다른 기준으로
    잘리고, 그러면 "포기분이 회차 전체의 부분집합"이라는 관계가 합치는 과정에서 깨진다.
    """
    _merge_one(total, summary, FAILURE_KEY, TRUNCATED_KEY)
    _merge_one(total, summary, ABANDONED_KEY, ABANDONED_TRUNCATED_KEY)


def _merge_one(
    total: dict[str, object], summary: dict[str, object], key: str, truncated_key: str
) -> None:
    """사유 표 한 쌍(표와 잘린 수)을 합친다."""
    counts: dict[tuple[str, str], int] = {}
    samples: dict[tuple[str, str], list[str]] = {}
    messages: dict[tuple[str, str], str] = {}
    dropped = 0
    for source in (total, summary):
        rows = source.get(key)
        for one in rows if isinstance(rows, list) else ():
            if not isinstance(one, dict):
                continue
            row_key = (str(one.get("kind", "")), str(one.get("stage", "")))
            raw = one.get("count", 0)
            counts[row_key] = counts.get(row_key, 0) + (raw if isinstance(raw, int) else 0)
            kept = samples.setdefault(row_key, [])
            for sample in one.get("samples") or ():
                if len(kept) >= MAX_FAILURE_SAMPLES:
                    break
                text = str(sample)
                if text not in kept:
                    kept.append(text)
            # 먼저 본 메시지를 지킨다 — 저장소 쪽 원장과 같은 규칙이다(먼저 터진 쪽이 원인에
            # 가깝고, 뒤는 그 결과일 수 있다).
            if (message := str(one.get("message") or "")) and row_key not in messages:
                messages[row_key] = message
        value = source.get(truncated_key)
        dropped += value if isinstance(value, int) else 0
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0][0], item[0][1]))
    total[key] = [
        {
            "kind": kind,
            "stage": stage,
            "count": count,
            "samples": samples.get((kind, stage), []),
            "message": messages.get((kind, stage), ""),
        }
        for (kind, stage), count in ordered[:MAX_FAILURE_KINDS]
    ]
    total[truncated_key] = dropped + max(0, len(ordered) - MAX_FAILURE_KINDS)


@dataclass(frozen=True)
class DrainOutcome:
    """회차를 반복해 돌린 결과."""

    summary: dict[str, object]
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
    total: dict[str, object] = {
        **dict.fromkeys(SUMMARY_KEYS, 0),
        FAILURE_KEY: [],
        TRUNCATED_KEY: 0,
        ABANDONED_KEY: [],
        ABANDONED_TRUNCATED_KEY: 0,
    }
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
        if _count(summary, "deferred"):
            # 예산 검사와 연기는 워커가 담당한다. 새 벡터 없이도 진행한 경우만 계속한다.
            if _count(summary, "done") and not _count(summary, "failed"):
                continue
            return DrainOutcome(summary=total, passes=passes, exhausted=True, exit_code=0)
        if is_drained(summary):
            return DrainOutcome(
                summary=total, passes=passes, exhausted=bool(_count(total, "deferred")), exit_code=0
            )
    return DrainOutcome(summary=total, passes=passes, exhausted=True, exit_code=0)


#: 회차 요약이 사유를 싣는 키. **글자로 적는다** — 이 모듈은 오케스트레이터 환경에서 돌아
#: `src.*`를 불러올 수 없다(AGENTS.md의 배선 규칙). 그래서 두 쪽이 같은 글자를 쓰는지는
#: 시험이 막는다(`tests/unit/test_index_failure_verdict.py`) — 이 저장소가 단계 이름에
#: 쓰는 것과 같은 방법이다.
FAILURE_KEY = "failure_kinds"
TRUNCATED_KEY = "failure_kinds_truncated"
#: 같은 요약이 싣는 **포기분만 추린** 사유 표. 같은 시험이 저쪽과 이쪽의 글자를 대조한다.
ABANDONED_KEY = "abandoned_kinds"
ABANDONED_TRUNCATED_KEY = "abandoned_kinds_truncated"

#: 사유 표의 상한. 회차를 여러 번 돌려 표를 합칠 때 다시 쓰이므로 이 쪽에도 있어야 한다 —
#: 같은 값이라는 것은 위와 같은 시험이 막는다. 최악 크기의 근거는 `src/core/services/
#: search_failures.py`가 소유한다.
MAX_FAILURE_KINDS = 5
MAX_FAILURE_SAMPLES = 3


def _account_refusal(record: dict[str, object]) -> str:
    """계정 거절로 미룬 작업과 내부 일일 예산 소진을 구분한다."""
    rows = record.get(FAILURE_KEY)
    if isinstance(rows, list):
        for row in rows:
            kind = row.get("kind") if isinstance(row, dict) else None
            if kind == "AIProviderError:402":
                return "임베딩 공급자가 결제를 요구했다(HTTP 402). 선불 잔액과 결제 상태를 확인한다"
            if kind in ("AIProviderError:401", "AIProviderError:403"):
                return f"임베딩 공급자가 계정을 거절했다({kind}). 인증과 권한을 확인한다"
    return ""


def index_failure_reason(record: dict[str, object]) -> str:
    """이 회차를 실패로 볼 이유. 없으면 빈 문자열.

    실행 오류, 공급자의 계정 거절, 작업 전부 실패를 구분한다.

    ## 한 건의 일시 실패로는 빨간불을 켜지 않는다 (2026-11-25에 뒤집었다)

    전에는 `failed >= 1`이면 빨간불이었다. 그 근거는 "색인은 실패해도 다음 시도가 예약되므로
    아무도 보지 않으면 같은 공고가 조용히 포기 상태까지 간다"였다. **그 두려움은 이미 다른
    경로로 막혀 있다**: 시도 상한에 닿아 포기되는 순간 `abandonment_reason`이 같은 회차에서
    같은 웹훅으로 알림을 보낸다(`search_sync`가 그 전이에서만 `abandoned`를 올린다). 전이와
    알림이 한 회차·한 경로라 묻히는 창이 없고, 회차가 하루 두 번이라 지속적인 실패는 이틀
    안에 그 경로로 반드시 울린다.

    그래서 남은 것은 대가뿐이었다. 평소 실패는 수백 건 중 한두 건인데(실측: 267건 중 1건),
    그때마다 회차가 빨갛게 되면 **그 빨간불은 새로 생긴 문제를 더 이상 알려주지 못한다** —
    `abandonment_reason`이 포기를 실패로 올리지 않는 이유와 같은 판단이다.

    ## "아무것도 색인하지 못했다"는 평소와 섞이지 않는다

    `done == 0`이고 실패가 있으면 그 회차는 한 건도 들어가지 못한 것이다. 비율이나 상수로
    경계를 두지 않은 이유: 이 저장소는 근거 없는 상수를 거부한다(임계는 선언이 소유하고 잡음
    바닥에서 나온다). "전부 실패"는 발명한 숫자가 아니라 **뜻이 하나뿐인 사건**이라 그 자리에
    쓸 수 있다.

    사유를 함께 싣는다. 사유 없이 개수만 말하면 빨간불을 보고 할 수 있는 행동이 없다 —
    실제로 그렇게 끝난 회차가 있었고, 그 사유는 재시도가 성공하면서 지워졌다.
    """
    exit_code = record.get("exit_code")
    if exit_code:
        return f"색인 실행이 종료 코드 {exit_code}로 끝났다{_failure_detail(record)}"
    if refusal := _account_refusal(record):
        return refusal + _failure_detail(record)
    failed = record.get("failed")
    done = record.get("done")
    if isinstance(failed, int) and failed and isinstance(done, int) and done == 0:
        return (
            f"색인이 한 건도 들어가지 못했다 — 받은 작업 중 {failed}건이 전부 실패했다"
            f"{_failure_detail(record)}"
        )
    return ""


def index_failure_note(record: dict[str, object]) -> str:
    """빨간불로 바꾸지 않고 **남겨만 둘** 사유. 없으면 빈 문자열.

    일시 실패가 여기로 온다. 알림을 보내지 않는 이유는 위 함수가 적은 그대로다 — 포기 알림이
    보장되어 있으므로 여기서 또 쏘면 평소마다 노란불이 울려 같은 소음이 된다. 그래도 **적기는
    한다**: 사유가 요약에 실려 있고(`search_failures`), 적지 않으면 회차가 끝난 뒤 그것을 읽을
    자리가 없다.
    """
    failed = record.get("failed")
    if not (isinstance(failed, int) and failed):
        return ""
    done = record.get("done")
    if isinstance(done, int) and done == 0:
        # 전부 실패는 위에서 빨간불로 잡는다. 여기서 또 적으면 같은 사건이 두 줄로 보인다.
        return ""
    return f"색인에서 {failed}건이 실패했고 다음 시도가 예약됐다{_failure_detail(record)}"


def index_advisories(record: dict[str, object]) -> tuple[str, ...]:
    """빨간불로 바꾸지 않고 **경고로만 남길 줄들**. 없으면 빈 묶음.

    셋을 한 자리에 모으는 이유 둘이다.

    - **무엇이 말할 가치가 있는가는 판단이다.** 배선은 판단을 갖지 않는다(그 경계는
      `tests/unit/test_dag_thinness.py`가 지킨다). 배선에 조건을 하나씩 늘리면 그 판단이
      오케스트레이터 환경으로 흘러 들어가고, 거기서는 시험할 수 없다.
    - **순서가 뜻을 갖는다.** 큐에 남은 것 -> 실패 사유 순으로 읽어야 "이번에 못 한 일"과
      "이번에 틀어진 일"이 구분된다. 부르는 쪽마다 순서를 정하면 회차 로그를 나란히 읽을 수
      없다.

    포기는 여기 담지 않는다 — 그것만 알림까지 나가므로 부르는 쪽이 따로 다룬다.
    """
    if _account_refusal(record):
        return ()
    return tuple(line for line in (pending_reason(record), index_failure_note(record)) if line)


def _failure_detail(record: dict[str, object]) -> str:
    """회차 전체 사유를 글로. 없으면 빈 문자열.

    글을 만드는 자리를 하나로 두는 이유: 빨간불과 로그가 각자 꾸미면 같은 사건이 다른 말로
    보이고, 그러면 알림과 로그를 맞춰 읽을 수 없다. **서식은 이 모듈이 갖지 않는다** —
    알림 전부가 같은 모양을 쓰게 `diagnostics.failure_lines`가 소유한다.
    """
    return _detail_of(record, FAILURE_KEY, TRUNCATED_KEY)


def _detail_of(record: dict[str, object], key: str, truncated_key: str) -> str:
    """사유 표 한 쌍을 앞에 줄바꿈이 붙은 글로. 표가 비면 빈 문자열."""
    lines = failure_lines(record.get(key), record.get(truncated_key))
    return (NEWLINE + NEWLINE.join(lines)) if lines else ""


def worker_failure_reason(result: CommandResult, *, running: bool) -> str:
    """워커를 멈추거나 켜지 못한 이유. 없으면 빈 문자열.

    **지금 이것을 부르는 배선은 없다** — 남겨 두는 이유는 `build_worker_argv`에 있다.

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
    if not (isinstance(abandoned, int) and abandoned):
        return ""
    # **사유를 함께 싣는다.** 전에는 개수만 말하고 "실패 기록에서 사유를 보라"로 끝났다 — 그
    # 글을 받은 사람이 할 수 있는 일은 기계에 접속하는 것뿐이었고, 그 수고 때문에 알림을 봐도
    # 미루게 된다. 사유 표는 **이미 이 기록 안에 들어 있었다**(`parse_summary`가 요약에서
    # 읽어 싣는다) — 손에 쥔 증거를 쓰지 않고 있었다.
    head = (
        f"{abandoned}건을 포기했다 — 다시 시도하지 않으므로 그 공고는 색인되지 않는다. "
        f"사람이 손대야 한다"
    )
    if detail := _detail_of(record, ABANDONED_KEY, ABANDONED_TRUNCATED_KEY):
        return head + detail
    # 표가 비어 있을 때만 **기록이 사는 자리를 가리킨다.** 요약을 내놓는 쪽이 아직 그 표를
    # 싣지 않는 판일 수 있고(두 기계는 따로 배포된다), 그때 손잡이를 하나도 주지 않으면 받는
    # 사람이 어디서부터 볼지 정할 수 없다. 표가 있으면 이 줄을 붙이지 않는다 — 사유가 이미
    # 눈앞에 있는데 "가서 보라"를 덧붙이면 그 줄이 소음이 된다.
    return head + " — 사유는 실패 기록(rag_sync_failures)에 있다"


def abandonment_report(
    record: dict[str, object], *, context: tuple[str, ...] = ()
) -> IncidentReport | None:
    """포기 사건을 보고로 바꾼다 — 본론은 상자에, 나머지 겹은 **첨부로**. 포기가 없으면 `None`.

    ## 왜 보고가 필요한가 — 알림 하나에 네 겹이 들어온다

    포기분 사유(본론)·회차 전체 사유(정황)·종류마다의 메시지·경고(미뤄짐·회차 상한·일시 실패).
    넷을 모두 상자에 넣으면 받는 쪽 상한에서 **뒤쪽이 잘리고**, 잘린 자리가 하필 원인일 수 있다.

    그래서 본론만 상자에 끝까지 지키고 나머지는 전문 파일로 보낸다. **아무것도 버리지 않는다** —
    버리는 쪽을 고르면 "알림은 짧지만 사후 조회도 못 하는" 상태가 된다.

    역추적을 만들지 않는 이유: 포기는 **회차가 정상으로 끝났는데** 사람이 손대야 하는 사건이다.
    터진 예외도 실패한 명령도 없고, 증거는 수치와 사유 표뿐이다.
    """
    lead = abandonment_reason(record)
    if not lead:
        return None
    return reason_report(
        lead=lead.split(NEWLINE),
        sections=[
            (
                "회차 전체 실패 사유",
                failure_lines(record.get(FAILURE_KEY), record.get(TRUNCATED_KEY)),
            ),
            # 경고는 **머리말만** 싣는다. 일시 실패 경고가 같은 사유 표를 끌고 오는데, 그
            # 표는 바로 위 절에 이미 있다 — 한 첨부에 두 번 적으면 읽는 사람이 서로 다른 표로
            # 착각하고 견주려 한다.
            ("경고", [line.split(NEWLINE, 1)[0] for line in index_advisories(record)]),
            ("회차 수치", [f"- {key}: {record.get(key)}" for key in SUMMARY_KEYS]),
        ],
        # 같은 종류·같은 단계의 포기가 반복되는지를 사람이 알아야 한다. 개수를 지문에 넣지
        # 않는 이유: 개수는 회차마다 달라 같은 고장이 매번 다른 지문이 된다.
        signature_mark=_abandonment_mark(record),
        signature_kind="IndexAbandoned",
        filename="index-abandoned.txt",
        context=context,
    )


def _abandonment_mark(record: dict[str, object]) -> str:
    """포기를 묶는 짧은 글자 — 가장 많은 종류와 단계에서 나온다."""
    rows = record.get(ABANDONED_KEY)
    for one in rows if isinstance(rows, list) else ():
        if isinstance(one, dict):
            return f"{one.get('kind', '?')}@{one.get('stage', '?')}"
    return "unknown"


def pending_reason(record: dict[str, object]) -> str:
    """경고로 남길 이유. 실패는 아니지만 사람이 알아야 하는 것.

    미뤄진 작업과 회차 상한을 가른다 — 손 쓸 곳이 다르다. 앞쪽은 하루 예산을 올리거나 기다리는
    일이고, 뒤쪽은 회차 상한이나 한 회차의 처리량을 올리는 일이다. 뭉쳐 두면 "큐에 남았다"만
    남고 **무엇을 고쳐야 하는지가 사라진다.**
    """
    deferred = record.get("deferred")
    if isinstance(deferred, int) and deferred and not _account_refusal(record):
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


def coverage_report(record: dict[str, object]) -> IncidentReport | None:
    """마지막 측정에서 생성률이 95% 미만이면 회차당 한 번 경고한다."""
    total, indexed = record.get("vector_total"), record.get("vector_indexed")
    if (
        not isinstance(total, int)
        or not isinstance(indexed, int)
        or total <= 0
        or indexed < 0
        or indexed * 100 >= 95 * total
    ):
        return None
    return reason_report(
        lead=[
            f"활성 공고 벡터 생성률 {100 * indexed / total:.2f}% (기준 95%)",
            f"생성 {indexed}/{total}건 · 미색인 {total - indexed}건",
        ],
        sections=[],
        signature_kind="vector_coverage",
        signature_mark="below95",
        filename="coverage.txt",
    )


def index_warning_reports(
    record: dict[str, object], *, context: tuple[str, ...]
) -> list[tuple[str, IncidentReport]]:
    """색인 실패와 생성률 저하가 동시에 발생해도 두 원인을 따로 보고한다."""
    reports = []
    if report := abandonment_report(record, context=context):
        reports.append(("색인 포기 발생", report))
    if warning := coverage_report(record):
        reports.append(("벡터 생성률 하락", warning))
    return reports
