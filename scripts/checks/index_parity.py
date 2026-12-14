"""배포가 세운 묶음과 색인 배선이 **같은 묶음에 같은 신원으로** 닿는지 검사한다.

역할/범위: 색인 회차는 배포가 세워 둔 컨테이너 묶음 안에서 돌아야 한다. 그 묶음을 가리키는 값이
세 자리에 흩어져 있고(배포 셸, DAG 배선, 그 기계의 감시 유닛), 어긋나면 **배포한 뒤에야** 드러난다.

## 왜 경로 대조만으로는 부족했는가

경로는 이미 맞았다. 배포 셸의 `RAG_DIR`과 배선의 기본값은 글자까지 같았고 테스트가 그것을
대조해 통과했다. 그런데도 색인 회차 아홉 번이 전부 실패했다 — 검사 밖에 있던 것은 경로가 아니라
**그 경로에 닿는 신원**이었다. 배포는 그 자리를 root로 들어가고, 오케스트레이터는 접속 신원에서
파생된 비특권 사용자로 들어가 `cd`했다. 그 디렉터리의 부모는 그 사용자에게 닫혀 있었다.

그래서 축을 셋 둔다.

| 축 | 무엇을 막나 |
|---|---|
| **값** | 두 경로가 다른 묶음·다른 환경파일·없는 서비스를 가리키는 것 |
| **신원** | 닫힌 디렉터리를 비특권 셸이 들여다보는 것(디렉터리를 만지는 토큰이 `sudo` 앞에 오는 것) |
| **울타리** | 색인 명령이 보낼 모양을 검사받지 않고 원격으로 나가는 것 |

## 골든은 지금 돌고 있는 셸이다

기대값을 따로 적으면 사실이 셋이 되고(셸·배선·기대값) 둘만 고쳐지는 상태가 생긴다. 지금 그
기계를 세우는 것이 배포 셸이므로 그것을 읽는다.

## 값 축을 집합으로 보는 이유

전에는 "배선이 든 환경파일이 셸에도 있는가"만 봤다(한 방향 포함). 그러면 셸에만 있는 파일은
보이지 않고, 실제로 비밀값 파일 하나가 배선에서 빠진 채 통과했다. 집합이 같은지로 보면 어느
쪽에서 빠져도 걸린다.

## 한계

같은 묶음을 같은 신원으로 가리키는 것까지만 본다. 그 기계에서 `sudo`가 실제로 암호 없이 되는지,
환경파일의 **내용**이 무엇인지는 보지 않는다 — 배포 뒤에 그 기계에서 확인할 일이다.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

#: 지금 그 기계를 세우는 배포 셸 — 이 검사의 골든.
DEPLOY_SCRIPT = Path("scripts") / "gcp_deploy_rag.sh"

#: 그 기계에서 도는 감시 유닛. 같은 묶음 디렉터리의 설정 파일을 읽는다.
WATCH_UNIT = Path("deploy") / "rag-maintenance" / "taco-rag-watch.service"

#: 색인 명령을 만드는 모듈. 울타리 축이 이 파일을 본다.
WIRING = Path("scripts") / "orchestration" / "indexing.py"

#: 전수 색인 회차의 배선. 한 줄 명령을 쓰는 유일한 자리다.
REINDEX_DAG = Path("dags") / "reindex_all.py"

#: 울타리를 거치지 않고 원격으로 내보내는 함수 이름.
UNFENCED_SENDER = "build_remote_command"

#: 울타리를 지나는 두 길. 색인 배선은 이 둘만 쓴다.
FENCED_ROUTES = ("wherever", "as_remote_shell")

_RAG_DIR = re.compile(r'^RAG_DIR="([^"]+)"', re.MULTILINE)
_ENV_ARGS = re.compile(r'^ENV_ARGS="([^"]*)"', re.MULTILINE)
_COMPOSE_CALL = re.compile(
    r"docker compose \$ENV_ARGS -f (\S+) -p (\S+) --profile (\S+)",
)
#: 배포가 그 디렉터리를 특권으로 만지는 표시. 본문을 `bash -s`의 입력으로 흘려 넣던 때는
#: `sudo bash -s --`였고, 윈도우의 ssh 구현이 그 입력 자리를 가로채 본문을 삼키는 바람에
#: 올려서 실행하는 형태로 바뀌었다 — 표시도 그 자리를 따라간다.
_PRIVILEGED = "sudo bash /tmp/rag-deploy-"
_ENVIRONMENT_FILE = re.compile(r"^EnvironmentFile=-?(\S+)", re.MULTILINE)


class ParityError(Exception):
    """배포 셸에서 비교할 것을 읽어내지 못했다.

    조용히 "같다"로 넘기지 않는 이유: 읽어내지 못한 상태에서도 양쪽이 비어 같아 **통과한다.**
    그러면 이 검사는 아무것도 막지 않으면서 초록불을 준다.
    """


def _read(repo_root: Path, relative: Path) -> str:
    path = repo_root / relative
    return path.read_text(encoding="utf-8") if path.is_file() else ""


@dataclass(frozen=True)
class Bundle:
    """어느 묶음을 가리키는가 — 두 경로가 **같은 값을 들어야 하는** 것들.

    환경파일을 집합으로 담는 이유: 어느 쪽에서 빠져도 걸려야 한다. 목록으로 담고 한 방향
    포함만 보던 때 비밀값 파일 하나가 배선에서 빠진 채 통과했다.
    """

    directory: str
    compose_file: str
    compose_project: str
    env_files: frozenset[str]


@dataclass(frozen=True)
class DeployBundle:
    """배포 셸이 세우는 묶음과, 그 자리에 **어떤 신원으로** 닿는가."""

    bundle: Bundle
    #: 디렉터리를 특권으로 만지는가. 신원 축이 이 사실을 전제로 판정한다.
    privileged: bool


@dataclass(frozen=True)
class WiringBundle:
    """배선이 가리키는 묶음과 그 안에서 띄우는 서비스들."""

    bundle: Bundle
    service: str
    profile: str
    reindex_service: str
    reindex_profile: str


def deploy_values(script: str) -> DeployBundle:
    """배포 셸이 쓰는 묶음 값."""
    directory = _RAG_DIR.search(script)
    env_args = _ENV_ARGS.search(script)
    compose = _COMPOSE_CALL.search(script)
    if directory is None or env_args is None or compose is None:
        raise ParityError(
            f"{DEPLOY_SCRIPT.as_posix()}에서 묶음 값을 읽어내지 못했다 — "
            f"디렉터리={directory is not None}, 환경파일={env_args is not None}, "
            f"compose 호출={compose is not None}"
        )
    compose_file, project, _profile = compose.groups()
    return DeployBundle(
        bundle=Bundle(
            directory=directory.group(1),
            compose_file=compose_file,
            compose_project=project,
            env_files=frozenset(re.findall(r"--env-file (\S+)", env_args.group(1))),
        ),
        privileged=_PRIVILEGED in script,
    )


def wiring_values() -> WiringBundle:
    """배선이 환경 주입 없이 쓰는 묶음 값.

    `dags/_config.py`에서 읽는다 — 그 파일이 배선 값의 유일한 자리이고, 여기서 또 적으면 사실이
    셋이 되어 둘만 고쳐지는 상태가 생긴다.
    """
    from dags._config import IndexConfig

    config = IndexConfig.from_environment()
    return WiringBundle(
        bundle=Bundle(
            directory=config.directory,
            compose_file=config.compose_file,
            compose_project=config.compose_project,
            env_files=frozenset(config.env_files),
        ),
        service=config.service,
        profile=config.profile,
        reindex_service=config.reindex_service,
        reindex_profile=config.reindex_profile,
    )


#: 두 쪽이 같은 값을 들어야 하는 칸과, 어긋났을 때 무엇이 깨지는가.
COMPARED: tuple[tuple[str, str], ...] = (
    ("directory", "색인이 배포가 세운 묶음이 아닌 자리를 가리킨다"),
    ("compose_file", "색인이 떠 있는 묶음과 다른 정의를 읽는다"),
    ("compose_project", "색인이 떠 있는 저장소를 보지 못한다"),
    ("env_files", "색인이 배포와 다른 접속 문자열로 돈다"),
)


def value_mismatches(deploy: Bundle, wiring: Bundle) -> list[str]:
    """두 경로가 든 묶음 값이 어긋난 자리."""
    mismatches = []
    for name, consequence in COMPARED:
        expected, actual = getattr(deploy, name), getattr(wiring, name)
        if expected != actual:
            mismatches.append(
                f"`{name}`이 배포 셸과 배선에서 다르다 — 배포={expected!r}, 배선={actual!r}: "
                f"{consequence}"
            )
    return mismatches


def missing_services(compose: str, wiring: WiringBundle) -> list[str]:
    """묶음 정의에 없는 서비스·프로필을 배선이 가리키는 자리.

    없는 이름을 기본값으로 두면 색인이 **배포한 뒤에야** 실패한다.
    """
    if not compose:
        raise ParityError("묶음 정의 파일을 읽지 못했다 — 이 검사가 공회전한다")
    violations = []
    pairs = (
        ("service", wiring.service, "profile", wiring.profile),
        ("reindex_service", wiring.reindex_service, "reindex_profile", wiring.reindex_profile),
    )
    for service_key, service, profile_key, profile in pairs:
        if f"  {service}:" not in compose:
            violations.append(f"`{service_key}`가 가리키는 서비스 `{service}`가 묶음 정의에 없다")
        if f"profiles: [{profile}]" not in compose:
            violations.append(f"`{profile_key}`가 가리키는 프로필 `{profile}`이 묶음 정의에 없다")
    return violations


def unit_mismatches(unit: str, directory: str) -> list[str]:
    """감시 유닛이 다른 디렉터리의 설정을 읽는 자리.

    **지금 어느 검사도 보지 않던 세 번째 자리다.** 묶음을 옮기면 이 유닛만 옛 자리를 가리킨 채
    남고, 그 상태는 조용하다 — 유닛의 `EnvironmentFile`은 없는 파일을 무시하도록 적혀 있어
    알림 주소가 **빈 값으로** 돌기 때문이다(그 기계의 고장을 아무도 받지 못한다).
    """
    paths = _ENVIRONMENT_FILE.findall(unit)
    if not paths:
        raise ParityError(
            f"{WATCH_UNIT.as_posix()}에서 설정 파일 경로를 읽어내지 못했다 — 이 검사가 공회전한다"
        )
    expected = directory.rstrip("/")
    return [
        f"감시 유닛이 묶음 디렉터리 밖의 설정을 읽는다 — 유닛={path!r}, 묶음={expected!r}: "
        f"묶음을 옮기면 이 유닛만 옛 자리를 가리킨 채 남고, 없는 파일은 무시되므로 "
        f"알림 주소가 빈 값으로 돈다"
        for path in paths
        if path.rsplit("/", 1)[0] != expected
    ]


def identity_violations(
    directory: str, commands: Mapping[str, Sequence[str]], *, privileged: bool
) -> list[str]:
    """비특권 셸이 닫힌 디렉터리를 들여다보는 자리.

    ## 왜 글자만으로 판정할 수 있는가

    배포가 그 자리를 특권으로 만지고 그 자리가 **다른 사용자의 집 아래**라면, 접속 신원으로는
    그 디렉터리에 들어갈 수 없다(부모가 닫혀 있다). 그러면 디렉터리를 만지는 일은 전부 특권
    명령의 인자여야 하고, 그것은 명령의 토큰 순서로 확인된다 — 그 기계에 접속하지 않아도 된다.

    실제로 이 자리가 검사 밖에 있는 동안 색인 회차 아홉 번이 전부 `cd: Permission denied`로
    끝났다. 경로 대조는 통과했다 — 경로는 맞았고 신원이 틀렸다.
    """
    if not (privileged and directory.startswith("/home/")):
        # 배포가 평범한 사용자로 닿는 자리이거나 집 디렉터리 밖이면 이 제약이 없다. 제약을
        # 남겨 두면 구성을 바꾼 날 **정상 작업이 막힌다.**
        return []
    if not commands:
        raise ParityError("색인 명령을 하나도 읽지 못했다 — 이 검사가 공회전한다")
    violations = []
    for name, command in commands.items():
        tokens = list(command)
        if "cd" in tokens:
            violations.append(
                f"`{name}`이 작업 디렉터리를 옮긴다(`cd`) — 접속 신원에게 그 디렉터리의 부모가 "
                f"닫혀 있어 거절되고, 그 뒤 명령은 아예 돌지 않는다"
            )
        touching = [index for index, token in enumerate(tokens) if directory in token]
        if not touching:
            violations.append(
                f"`{name}`이 묶음 디렉터리를 가리키지 않는다 — 상대 경로로 넘기면 부르는 "
                f"프로세스의 작업 디렉터리에서 풀려 그 자리의 다른 파일로 돈다"
            )
            continue
        if "sudo" not in tokens:
            violations.append(
                f"`{name}`이 특권 없이 그 디렉터리에 닿는다 — 비특권 셸에게 그 자리는 "
                f"들여다볼 수조차 없다"
            )
            continue
        if tokens.index("sudo") > touching[0]:
            violations.append(
                f"`{name}`에서 디렉터리를 처음 만지는 토큰이 `sudo` 앞에 있다"
                f"(`{tokens[touching[0]]}`) — 그 토큰은 비특권 셸이 풀고, 거절된다"
            )
    return violations


def index_commands(wiring: WiringBundle) -> dict[str, list[str]]:
    """배선이 그 기계에 보내는 명령들 — 신원 축이 보는 대상.

    빌더를 **전부** 넣는다. 하나만 보면 나머지가 같은 모양으로 깨질 수 있고, 실제로 여러 빌더가
    같은 머리말을 각각 만들고 있었다. 그 기계의 디렉터리를 만지는 명령이 새로 생기면 여기에
    더한다 — 더하지 않으면 그 명령만 신원 축 **밖**에 있고, 비특권 셸에 거절당하는 그 결함이
    그 명령에서 되살아난다(실제로 색인 회차 아홉 번이 그렇게 끝났다).
    """
    from scripts.orchestration.indexing import (
        ComposeTarget,
        build_choice_argv,
        build_index_argv,
        build_reindex_argv,
        build_worker_argv,
    )

    target = ComposeTarget(
        directory=wiring.bundle.directory,
        compose_file=wiring.bundle.compose_file,
        project_name=wiring.bundle.compose_project,
        env_files=tuple(sorted(wiring.bundle.env_files)),
        service=wiring.service,
        profile=wiring.profile,
    )
    return {
        "build_index_argv": list(build_index_argv(target, max_new_per_day=1)),
        "build_worker_argv": list(build_worker_argv(target, running=True)),
        "build_reindex_argv": list(build_reindex_argv(target, max_new_chunks=1, batch_limit=1)),
        "build_choice_argv": list(build_choice_argv(target)),
    }


def fence_violations(wiring_source: str, dag_source: str) -> list[str]:
    """색인 명령이 울타리를 지나지 않는 자리.

    수집에만 있던 보호가 색인에 없다는 사실이 이 결함의 조건이었다 — 색인은 셸 문자열을 직접
    만들어 보냈으므로, 금지 글자(`&`)가 섞인 명령이 아무 거절 없이 나갔다.

    글자가 아니라 **실제 호출**로 본다. 주석과 문서화 문자열에 적힌 이름으로 판정하면 호출을
    되돌려도 통과한다.
    """
    violations = []
    calls = _called_names(wiring_source, WIRING)
    if UNFENCED_SENDER in calls:
        violations.append(
            f"{WIRING.as_posix()}가 `{UNFENCED_SENDER}`를 직접 부른다 — 보낼 모양을 검사하는 "
            f"울타리를 지나지 않아, 셸이 뜻을 갖는 글자가 섞인 명령이 그대로 나간다"
        )
    if not any(route in calls for route in FENCED_ROUTES):
        violations.append(
            f"{WIRING.as_posix()}가 울타리를 지나는 길을 쓰지 않는다 — "
            f"{', '.join(f'`{name}`' for name in FENCED_ROUTES)} 중 하나를 거쳐야 한다"
        )
    if dag_source and "as_remote_shell" not in _called_names(dag_source, REINDEX_DAG):
        violations.append(
            f"{REINDEX_DAG.as_posix()}가 한 줄 명령을 울타리 밖에서 만든다 — "
            f"그 연산자는 명령을 템플릿 한 줄로 받으므로 `as_remote_shell`로 만들어야 한다"
        )
    return violations


def _called_names(source: str, origin: Path) -> set[str]:
    tree = ast.parse(source, filename=origin.as_posix())
    return {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }


def check_repo(repo_root: Path) -> list[str]:
    """위반 목록. 비어 있으면 통과."""
    script = _read(repo_root, DEPLOY_SCRIPT)
    if not script:
        raise ParityError(
            f"{DEPLOY_SCRIPT.as_posix()}를 읽을 수 없다 — 골든이 없으면 이 검사가 공회전한다"
        )
    deploy = deploy_values(script)
    wiring = wiring_values()
    directory = wiring.bundle.directory

    violations = value_mismatches(deploy.bundle, wiring.bundle)
    violations += missing_services(_read(repo_root, Path(wiring.bundle.compose_file)), wiring)
    violations += unit_mismatches(_read(repo_root, WATCH_UNIT), directory)
    violations += identity_violations(
        directory, index_commands(wiring), privileged=deploy.privileged
    )
    violations += fence_violations(_read(repo_root, WIRING), _read(repo_root, REINDEX_DAG))
    return violations
