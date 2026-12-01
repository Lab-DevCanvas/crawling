"""같은 수집이 두 자리에서 예약돼 있지 않은지 검사한다.

역할/범위: 같은 일을 깨우는 자리는 **하나여야 한다**. 수집은 OS cron(`cron/crontab.example`)과
DAG(`dags/`) 둘 중 하나가 깨우고, 색인은 상시 워커 컨테이너와 색인 DAG 둘 중 하나가 깨운다.
수집 쪽이 둘 다 살아 있으면 **같은 수집이 두 번 돌아** 대상 사이트에 요청이 두 배로 가고,
메모리 배분도 깨진다 — 이 저장소에는 수집이 기계 메모리를 모두 먹어 기계가 통째로 응답 불능이
된 기록이 있다.

**왜 기계가 봐야 하는가**: 넘기는 일은 "한쪽을 지우고 다른 쪽을 켠다"는 두 동작이고, 배포
순서에만 의지하면 한쪽을 잊는다. 잊어도 **아무것도 실패하지 않는다** — 수집이 조용히 두 번 돌
뿐이다.

**저장소에 둘 다 있는 것은 정상이다.** 되돌릴 수 있어야 하므로 꺼진 쪽을 지우지 않고 남겨 둔다.
막아야 하는 것은 "둘 다 **켜져** 있는 것"이다.

그래서 판정 기준은 이것이다 — **활성 crontab 항목이 있으면 수집 DAG는 멈춘 상태로 태어나야
한다**(`is_paused_upon_creation=True`). 그러면 그 DAG가 배포돼도 사람이 켜기 전까지는 돌지 않고,
cron을 지우는 커밋에서 그 값을 함께 내리게 된다. 둘 중 하나만 있으면 아무 제약이 없다.

## 어느 DAG가 그 짝인지를 **무엇을 불러오는지**로 가린다

예약 시각 상수를 가진 DAG를 수집으로 보던 때에는, 같은 상수를 가진 하루 요약 DAG가 수집으로
보였다. 그 상태에서 crontab을 되돌리면 검사기가 **하루 요약을 멈추라고** 말한다 — 그 DAG는
오지 않는 것이 신호인 DAG라, 멈추는 것이 정확히 막아야 하는 일이다.

그래서 두 짝 모두 **그 일을 하려면 반드시 불러와야 하는 것을 불러오는지**로 가린다. 파일 이름,
상수 이름, 예약 시각은 바뀌고 다른 DAG가 같은 것을 가질 수 있지만, 소스를 수집하려면 소스 하나를
컨테이너로 돌리는 함수를, 색인을 돌리려면 색인 실행 모듈을 거쳐야 한다.

## 색인에도 같은 짝이 있다

색인 쪽은 데이터가 깨지지 않는다 — 저장소 잠금이 뒤쪽을 **거절한다.** 그래서 겹치면 DAG 회차가
매번 실패로 끝나고, 사유는 "종료 코드 1"뿐이어서 원인을 가리키지 않는다. 고칠 곳은 코드가
아니라 배포 상태인데 화면은 코드가 틀렸다고 말한다.

둘 다 켜진 상태를 막아야 하는 이유가 그것이다. 그리고 그 상태는 **배포 순서에만 의지하면
잊는다** — 잊어도 코드는 아무것도 알려 주지 않으므로 기계가 봐야 한다.

판정 기준은 같은 모양이다 — **배포 스크립트가 상시 워커를 띄우고 있으면 색인 DAG는 멈춘
상태로 태어나야 한다.**
"""

from __future__ import annotations

import ast
from pathlib import Path

#: 수집을 예약하는 두 자리.
CRONTAB = Path("cron/crontab.example")
DAGS_DIR = Path("dags")

#: 수집을 하는 DAG임을 알아보는 표시 — 소스 하나를 컨테이너로 돌리는 함수를 불러오는 파일이
#: 그것이다. 예약 시각 상수로 가리지 않는 이유는 머리말에 있다(같은 상수를 가진 다른 DAG가
#: 수집으로 보였고, 그 상태에서 crontab을 되돌리면 검사기가 하루 요약을 멈추라고 말한다).
COLLECT_MODULE = "scripts.orchestration.containers"
COLLECT_NAME = "collect_source"

#: 멈춘 상태로 태어나게 하는 인자.
PAUSED_ARGUMENT = "is_paused_upon_creation"

#: 색인을 예약하는 다른 자리 — 상시 워커를 띄우는 배포 스크립트.
WORKER_DEPLOY = Path("scripts/gcp_deploy_rag.sh")

#: 그 스크립트가 띄우는 상시 워커 서비스의 이름.
WORKER_SERVICE = "sync-worker"

#: 그 스크립트가 "띄운다"고 말하는 방식.
WORKER_START = "up -d"

#: 색인을 하는 DAG임을 알아보는 표시 — 색인 실행 모듈을 불러오는 파일이 그것이다. 이름을
#: 적어 두는 대신 **무엇을 불러오는지**로 보는 이유: 파일 이름이나 상수 이름은 바뀌지만
#: 색인을 돌리려면 이 모듈을 거쳐야 한다.
INDEX_MODULE = "scripts.orchestration.indexing"


def active_crontab_entries(repo_root: Path) -> list[str]:
    """주석이 아닌 crontab 항목. 없으면 빈 목록."""
    path = repo_root / CRONTAB
    if not path.is_file():
        return []
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def collecting_dag_files(repo_root: Path) -> list[str]:
    """수집을 하는 DAG 파일 목록.

    글자로 찾지 않고 구문으로 본다 — 주석이나 문서화 문자열에 그 이름이 적힌 것을 수집으로
    오인하면, 설명을 적었다는 이유로 위반이 뜬다.
    """
    return _importers(repo_root, COLLECT_MODULE, COLLECT_NAME)


def always_on_worker_lines(repo_root: Path) -> list[str]:
    """배포 스크립트에서 상시 워커를 띄우는 활성 줄. 없으면 빈 목록."""
    path = repo_root / WORKER_DEPLOY
    if not path.is_file():
        return []
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#") and WORKER_START in line and WORKER_SERVICE in line
    ]


def indexing_dag_files(repo_root: Path) -> list[str]:
    """색인을 돌리는 DAG 파일 목록."""
    return _importers(repo_root, INDEX_MODULE)


def _importers(repo_root: Path, module: str, name: str | None = None) -> list[str]:
    """그 모듈(이름을 주면 그 이름까지) 을 불러오는 DAG 파일 목록."""
    directory = repo_root / DAGS_DIR
    if not directory.is_dir():
        return []
    found: list[str] = []
    for path in sorted(directory.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom) or node.module != module:
                continue
            if name is None or any(alias.name == name for alias in node.names):
                found.append(path.relative_to(repo_root).as_posix())
                break
    return found


def starts_paused(repo_root: Path, relative: str) -> bool:
    """그 DAG가 멈춘 상태로 태어나는가."""
    tree = ast.parse((repo_root / relative).read_text(encoding="utf-8"), filename=relative)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        for keyword in node.keywords:
            if keyword.arg == PAUSED_ARGUMENT:
                return isinstance(keyword.value, ast.Constant) and keyword.value.value is True
    return False


def _violations(
    repo_root: Path, *, other: str, count: int, dags: list[str], effect: str
) -> list[str]:
    if not count or not dags:
        return []
    return [
        f"{other}의 활성 항목이 {count}개 남아 있는데 {relative}가 "
        f"{PAUSED_ARGUMENT}=True 없이 예약된다 — 배포되면 {effect}. "
        f"전환이 끝나 그 항목을 지울 때 이 인자도 함께 내릴 것"
        for relative in dags
        if not starts_paused(repo_root, relative)
    ]


def check_repo(repo_root: Path) -> list[str]:
    """위반 목록. 비어 있으면 통과."""
    return _violations(
        repo_root,
        other=CRONTAB.as_posix(),
        count=len(active_crontab_entries(repo_root)),
        dags=collecting_dag_files(repo_root),
        effect="같은 수집이 두 번 돈다",
    ) + _violations(
        repo_root,
        other=WORKER_DEPLOY.as_posix(),
        count=len(always_on_worker_lines(repo_root)),
        dags=indexing_dag_files(repo_root),
        effect="상시 워커와 DAG가 같은 큐를 보고, 어느 쪽이 처리했는지 보이지 않는다",
    )
