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


def check_repo(repo_root: Path) -> list[str]:
    """위반 목록. 비어 있으면 통과."""
    entries = active_crontab_entries(repo_root)
    dags = scheduled_dag_files(repo_root)
    if not entries or not dags:
        return []
    violations = [
        f"{CRONTAB.as_posix()}의 활성 항목이 {len(entries)}개 남아 있는데 {relative}가 "
        f"{PAUSED_ARGUMENT}=True 없이 예약된다 — 배포되면 같은 수집이 두 번 돈다. "
        f"전환이 끝나 crontab 항목을 지울 때 그 인자도 함께 내릴 것"
        for relative in dags
        if not starts_paused(repo_root, relative)
    ]
    return violations
