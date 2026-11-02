"""지금 쓰는 수집 경로와 DAG 경로가 **같은 것을 실행하는지** 검사한다.

역할/범위: 전환 뒤에 "수집 결과가 전과 같다"를 말할 수 있어야 한다. 그 근거를 어디서 얻을지가
문제다 — 수집 대상 사이트의 내용은 계속 바뀌므로, 오늘 cron으로 돌린 것과 오늘 DAG로 돌린 것을
비교하면 차이가 생겼을 때 **그것이 우리 변경 때문인지 사이트 변경 때문인지 가릴 수 없다.**

## 그래서 무엇을 비교하는가

두 경로는 수집을 직접 하지 않는다. 둘 다 **같은 이미지의 같은 진입점을 컨테이너로 띄운다.**
그러면 저장되는 모양이 같은지는 따로 볼 필요가 없다 — 같은 명령이 같은 이미지에서 돌면 같은
코드가 돈다. 비교할 것은 **그 명령이 토큰 단위로 같은가**이고, 그것이 실제 위험 지점이다:
메모리 상한이 빠지거나, 스왑 차단이 사라지거나, 다른 환경파일을 보거나, 진입점이 달라지는 것.

셸 스크립트를 **골든으로 쓴다.** 기대값을 따로 적어 두지 않는 이유: 적어 두면 셋이 되고(셸,
배선, 기대값), 셋 중 둘만 고쳐지는 상태가 생긴다. 지금 돌고 있는 것이 기준이므로 그것을 읽는다.

양쪽을 같은 방향으로 함께 고치면 이 검사는 통과한다 — 그것이 의도다. 둘은 **같이 움직여야**
한다. 한쪽만 바뀌는 것이 막아야 하는 일이다.

## 비교하는 축이 둘인 이유

**모양**만 비교하면 값이 함께 흘러가는 것을 보지 못한다. 배선이 만드는 명령을 셸의 기본값으로
만들어 비교하기 때문에, 셸의 기본값을 바꾸면 **양쪽이 같이 바뀌어 통과한다.** 실제로 그랬다 —
셸의 이미지 이름을 바꿔 봤는데 검사가 통과했다.

그래서 축을 둘 둔다:

1. **모양** — 같은 값에서 출발했을 때 토큰 목록이 같은가(인자가 빠지거나 더해지는 것).
2. **값** — 두 경로가 **각자 들고 있는 기본값**이 같은가(이미지 이름, 메모리 상한, 환경파일).

환경파일은 경로의 **마지막 조각**만 비교한다. 배선은 기계의 작업 디렉터리에 의지하지 않으려고
절대 경로로 만들고, 셸은 `cd <저장소>`를 전제로 상대 경로를 쓴다 — 가리키는 파일은 같다.

## 한계

같은 명령을 띄우는 것까지만 본다. 이미지 안에서 무엇이 달라졌는지는 이 검사의 대상이 아니다 —
그것은 이미지를 만드는 쪽의 테스트가 본다. 환경파일의 **내용**도 보지 않는다(비밀값이고, 기계마다
다르다). 전환 전에 실제 수집을 한 번 돌려 소스별 문서 수를 기록으로 남기는 일이 그 빈 곳을 메운다.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path

from scripts.orchestration.containers import COLLECTOR_ENTRYPOINT, ContainerSpec, build_command

#: 지금 수집을 돌리는 셸 스크립트 — 이 검사의 골든.
SHELL_SCRIPT = Path("cron") / "collect_all.sh"

#: 그 스크립트가 컨테이너 인자를 모아 두는 배열의 이름.
OPTIONS_ARRAY = "DOCKER_RUN_OPTS"

#: 셸이 쓰는 기본값의 이름 — `${이름:-기본값}` 꼴로 적혀 있다.
DEFAULT_PATTERN = re.compile(r'^([A-Z_]+)="\$\{\1:-([^}]*)\}"', re.MULTILINE)

#: 비교에 쓰는 소스 이름. 어느 이름이든 결과가 같아야 하므로 하나로 고정한다.
SAMPLE_SOURCE = "linkareer"


class ParityError(Exception):
    """셸 스크립트에서 비교할 것을 읽어내지 못했다."""


def shell_defaults(script: str) -> dict[str, str]:
    """셸이 환경으로 덮을 수 있게 둔 값들의 기본값."""
    return {name: value for name, value in DEFAULT_PATTERN.findall(script)}


def _expand(token: str, defaults: dict[str, str]) -> str:
    """`"$VAR"` 꼴을 기본값으로 바꾼다."""
    for name, value in defaults.items():
        token = token.replace(f"${{{name}}}", value).replace(f"${name}", value)
    return token


def shell_command(script: str, *, source: str = SAMPLE_SOURCE) -> list[str]:
    """셸 스크립트가 소스 하나를 돌릴 때 실제로 만드는 명령.

    배열과 실행 줄을 **따로** 읽어 잇는다. 실행 줄에 배열이 펼쳐지는 자리가 있으므로, 그 자리에
    배열을 넣어야 셸이 만드는 것과 같아진다.
    """
    defaults = shell_defaults(script)

    options = _options(script, defaults)
    entrypoint = _entrypoint(script, source)
    return ["docker", "run", *options, *entrypoint]


def _options(script: str, defaults: dict[str, str]) -> list[str]:
    match = re.search(rf"^{OPTIONS_ARRAY}=\((.*?)^\)", script, re.MULTILINE | re.DOTALL)
    if match is None:
        raise ParityError(f"{SHELL_SCRIPT.as_posix()}에서 `{OPTIONS_ARRAY}` 배열을 찾지 못했다")
    tokens: list[str] = []
    for raw in shlex.split(match.group(1), comments=True):
        tokens.append(_expand(raw, defaults))
    return tokens


def _entrypoint(script: str, source: str) -> list[str]:
    """소스 하나를 돌리는 줄에서 컨테이너 안 명령을 읽는다."""
    pattern = re.compile(
        rf'docker run "\$\{{{OPTIONS_ARRAY}\[@\]}}" '
        rf'((?:timeout [^|&\n]*?)?python [^|&\n]*?"\$source")'
    )
    match = pattern.search(script)
    if match is None:
        raise ParityError(f"{SHELL_SCRIPT.as_posix()}에서 소스 하나를 돌리는 줄을 찾지 못했다")
    defaults = shell_defaults(script)
    return [
        _expand(token, defaults).replace("$source", source) for token in shlex.split(match.group(1))
    ]


def wiring_command(script: str, *, source: str = SAMPLE_SOURCE) -> list[str]:
    """DAG 배선이 같은 소스를 돌릴 때 만드는 명령.

    셸의 기본값을 그대로 넣어 만든다 — 배선의 기본값은 기계에 맞춰 절대 경로가 되므로, 값이
    아니라 **모양**을 비교하려면 같은 값에서 출발해야 한다. 배선 기본값 자체는
    `tests/unit/test_collection_dag_contract.py`가 따로 고정한다.
    """
    defaults = shell_defaults(script)
    spec = ContainerSpec(
        image=defaults.get("IMAGE_NAME", ""),
        memory_limit=defaults.get("COLLECTOR_MEMORY_LIMIT", ""),
        env_file=defaults.get("ENV_FILE", ""),
        time_limit_seconds=int(defaults.get("COLLECTOR_TIME_LIMIT_SECONDS", "0")),
    )
    return build_command(spec, *COLLECTOR_ENTRYPOINT, source)


#: 두 경로가 각자 들고 있어야 하는 값 — 셸의 이름 ↔ 배선의 칸.
#:
#: 환경파일은 경로의 마지막 조각만 비교한다(위 머리말).
SHARED_DEFAULTS: tuple[tuple[str, str, bool], ...] = (
    ("IMAGE_NAME", "image", False),
    ("COLLECTOR_MEMORY_LIMIT", "memory_limit", False),
    ("ENV_FILE", "env_file", True),
    ("COLLECTOR_TIME_LIMIT_SECONDS", "time_limit_seconds", False),
)


def default_mismatches(script: str, wiring_defaults: dict[str, str]) -> list[str]:
    """두 경로의 기본값이 어긋난 자리.

    모양 비교가 보지 못하는 축이다 — 그쪽은 셸의 값을 받아 쓰므로 값이 함께 흘러간다.
    """
    shell = shell_defaults(script)
    mismatches: list[str] = []
    for shell_name, wiring_name, basename_only in SHARED_DEFAULTS:
        expected = shell.get(shell_name)
        actual = wiring_defaults.get(wiring_name)
        if expected is None or actual is None:
            mismatches.append(
                f"`{shell_name}`/`{wiring_name}`을 한쪽에서 읽지 못했다 — "
                f"셸={expected!r}, 배선={actual!r}"
            )
            continue
        if basename_only:
            expected, actual = Path(expected).name, Path(actual).name
        if expected != actual:
            mismatches.append(
                f"`{shell_name}`의 기본값이 배선의 `{wiring_name}`과 다르다 — "
                f"셸={expected!r}, 배선={actual!r}"
            )
    return mismatches


def check_repo(repo_root: Path) -> list[str]:
    """위반 목록. 비어 있으면 통과."""
    path = repo_root / SHELL_SCRIPT
    if not path.is_file():
        # 셸이 사라진 뒤에는 비교할 골든이 없다 — 전환이 끝난 상태이므로 제약도 없다.
        return []
    script = path.read_text(encoding="utf-8")

    violations: list[str] = []
    shell = shell_command(script)
    wiring = wiring_command(script)
    if shell != wiring:
        violations.append(
            "수집 경로 둘이 다른 명령을 만든다 — 전환 뒤 '결과가 전과 같다'를 말할 수 없다.\n"
            f"      {SHELL_SCRIPT.as_posix()}: {shell}\n"
            f"      dags/ 배선:            {wiring}"
        )
    violations += default_mismatches(script, wiring_defaults())
    return violations


def wiring_defaults() -> dict[str, str]:
    """배선이 환경 주입 없이 쓰는 값들.

    `dags/_config.py`에서 읽는다 — 그 파일이 배선 값의 유일한 자리이고, 여기서 값을 또 적으면
    셋이 되어 둘만 고쳐지는 상태가 생긴다.
    """
    from dags._config import CollectionConfig

    config = CollectionConfig.from_environment()
    return {
        "image": config.image,
        "memory_limit": config.memory_limit,
        "env_file": config.env_file,
        "time_limit_seconds": str(config.container_time_limit_seconds),
    }
