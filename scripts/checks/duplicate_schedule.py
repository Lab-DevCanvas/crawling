"""같은 수집이 두 자리에서 예약돼 있지 않은지 검사한다.

역할/범위: 수집을 깨우는 자리는 **하나여야 한다**. 지금은 OS cron(`cron/crontab.example`)이 그
자리이고, 오케스트레이터로 옮기는 중이라 DAG(`dags/`)가 같은 일을 하게 된다. 둘이 동시에 살아
있으면 **같은 수집이 두 번 돌아** 대상 사이트에 요청이 두 배로 가고, 메모리 배분도 깨진다 —
이 저장소에는 수집이 기계 메모리를 모두 먹어 기계가 통째로 응답 불능이 된 기록이 있다.

**왜 기계가 봐야 하는가**: 전환은 "cron을 지우고 DAG를 켠다"는 두 동작이고, 배포 순서에만
의지하면 한쪽을 잊는다. 잊어도 **아무것도 실패하지 않는다** — 수집이 조용히 두 번 돌 뿐이다.
설계 문서가 이 검사를 약속했는데 실제로는 없었고, 그 사이 양쪽이 모두 저장소에 있었다.

**저장소에 둘 다 있는 것은 정상이다.** 전환하는 동안 DAG를 만들어 두고 cron을 아직 지우지 않는
구간이 반드시 생긴다. 막아야 하는 것은 "둘 다 **켜져** 있는 것"이다.

그래서 판정 기준은 이것이다 — **활성 crontab 항목이 있으면 수집 DAG는 멈춘 상태로 태어나야
한다**(`is_paused_upon_creation=True`). 그러면 그 DAG가 배포돼도 사람이 켜기 전까지는 돌지 않고,
cron을 지우는 커밋에서 그 값을 함께 내리게 된다. 둘 중 하나만 있으면 아무 제약이 없다.

## 색인에도 같은 짝이 있다

색인을 깨우는 자리도 둘이다. 지금은 **상시 워커 컨테이너**가 짧은 주기로 변경 큐를 보고, 그
컨테이너를 배포 스크립트가 띄운다 — 색인 쪽의 cron이 그것이다. 색인 DAG가 켜지면 둘이 같은
큐를 본다.

이쪽은 데이터가 깨지지 않는다 — 저장소 잠금이 뒤쪽을 **거절한다.** 그래서 겹치면 DAG 회차가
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

#: 수집을 깨우는 DAG임을 알아보는 표시. 이 이름의 상수를 가진 DAG 파일을 수집 예약으로 본다.
SCHEDULE_CONSTANT = "SCHEDULE_UTC"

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


def scheduled_dag_files(repo_root: Path) -> list[str]:
    """수집 시각을 가진 DAG 파일 목록.

    글자로 찾지 않고 구문으로 본다 — 주석이나 문서화 문자열에 그 이름이 적힌 것을 예약으로
    오인하면, 설명을 적었다는 이유로 위반이 뜬다.
    """
    directory = repo_root / DAGS_DIR
    if not directory.is_dir():
        return []
    found: list[str] = []
    for path in sorted(directory.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == SCHEDULE_CONSTANT
                for target in node.targets
            ):
                found.append(path.relative_to(repo_root).as_posix())
                break
    return found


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
    directory = repo_root / DAGS_DIR
    if not directory.is_dir():
        return []
    found: list[str] = []
    for path in sorted(directory.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == INDEX_MODULE:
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
        dags=scheduled_dag_files(repo_root),
        effect="같은 수집이 두 번 돈다",
    ) + _violations(
        repo_root,
        other=WORKER_DEPLOY.as_posix(),
        count=len(always_on_worker_lines(repo_root)),
        dags=indexing_dag_files(repo_root),
        effect="상시 워커와 DAG가 같은 큐를 보고, 어느 쪽이 처리했는지 보이지 않는다",
    )
