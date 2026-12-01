"""워크플로가 참조하는 저장소 비밀값이 허용된 것뿐인지 검사한다.

역할/범위: 비밀값의 단일 출처는 비밀값 저장소다. 워크플로가 `secrets.<이름>`으로 직접 꺼내 쓰면
**같은 값이 두 곳에 살게 되고, 어긋났을 때 어느 쪽이 쓰였는지 추적할 수 없다** — 한쪽만 고치고
배포하면 "고쳤는데 안 바뀌는" 현상이 생기는데 그 원인은 로그에 드러나지 않는다.

문서로 "직접 쓰지 말라"고 적어 두는 것만으로는 막히지 않는다. 새 워크플로를 쓰는 사람은 기존
워크플로를 복사해 시작하고, 거기 `secrets.MONGODB_URI` 같은 줄이 있으면 그대로 따라간다. 그래서
기계가 본다.

허용되는 것은 두 갈래뿐이다:
  - **부트스트랩 자격증명** — 비밀값 저장소에 접속하기 위한 값. 그 저장소에서 받을 수 없다.
  - **배포 수단 자격증명** — 비밀값 저장소와 무관한 배포 경로의 인증 수단.
"""

from __future__ import annotations

import re
from pathlib import Path

#: 워크플로가 직접 꺼내 써도 되는 저장소 비밀값과 그 이유.
#:
#: 이유를 함께 적게 한 것은 "하나만 더" 하는 식으로 목록이 늘어나는 것을 막기 위함이다. 값이
#: 비밀값 저장소에 들어갈 수 있는 것이라면 거기 넣고 이 목록에 더하지 않는다.
ALLOWED: dict[str, str] = {
    "INFISICAL_PROJECT_ID": "비밀값 저장소 접속용 부트스트랩 — 그 저장소에서 받을 수 없다",
    "INFISICAL_CLIENT_ID": "비밀값 저장소 접속용 부트스트랩 — 그 저장소에서 받을 수 없다",
    "INFISICAL_CLIENT_SECRET": "비밀값 저장소 접속용 부트스트랩 — 그 저장소에서 받을 수 없다",
    # 배포는 **영구 키를 들고 있지 않다.** GitHub이 그 실행에 대해 서명한 짧은 수명의 토큰을
    # GCP가 서비스 계정으로 바꿔 준다. 그래서 여기 있는 둘은 비밀이 아니라 **어디에 제시하고
    # 누구가 될 것인가**를 가리키는 주소다 — 비밀값 저장소에서 받을 수 없다. 배포 수단이
    # 그 저장소에 닿기 **전에** 필요한 값이기 때문이다(부트스트랩 셋과 같은 이유).
    "GCP_WIF_PROVIDER": "배포 수단이 신원을 제시할 자리 — 저장소에 닿기 전에 필요하다",
    "GCP_SA_EMAIL": "배포가 될 서비스 계정 — 저장소에 닿기 전에 필요하다",
    "GCP_PROJECT_ID": "배포 대상 식별자 — 배포 수단 설정이다",
}

#: GitHub이 실행마다 자동 발급하는 값. 사람이 등록하는 비밀값이 아니다.
_BUILT_IN = frozenset({"GITHUB_TOKEN"})

# **템플릿 표현식 안에서만** 찾는다. `secrets.` 뒤를 아무 데서나 집으면 파일 이름
# (`check_workflow_secrets.py`)까지 비밀값으로 읽는다 — 실제로 그렇게 오탐이 났다.
#
# 이름을 대문자로만 보지 않는 이유: 저장소 비밀값 이름은 대문자가 강제되지 않으므로,
# 소문자나 혼합 이름으로 등록하면 검사를 빠져나간다.
_REFERENCE = re.compile(r"\$\{\{[^}]*?secrets\.([A-Za-z_][A-Za-z0-9_]*)")
_WORKFLOW_DIR = Path(".github") / "workflows"


def referenced_secrets(workflow_dir: Path) -> dict[str, list[str]]:
    """비밀값 이름 → 그것을 참조하는 워크플로 파일 이름들."""
    found: dict[str, list[str]] = {}
    for path in sorted(workflow_dir.glob("*.yml")) + sorted(workflow_dir.glob("*.yaml")):
        for name in sorted(set(_REFERENCE.findall(path.read_text(encoding="utf-8")))):
            found.setdefault(name, []).append(path.name)
    return found


def find_violations(repo_root: Path) -> list[str]:
    workflow_dir = repo_root / _WORKFLOW_DIR
    if not workflow_dir.is_dir():
        return []

    violations: list[str] = []
    found = referenced_secrets(workflow_dir)
    for name, files in found.items():
        if name in ALLOWED or name in _BUILT_IN:
            continue
        violations.append(
            f"{', '.join(files)}: `secrets.{name}`을 직접 쓴다 — 그 값은 비밀값 저장소에 두고 "
            f"scripts/export_infisical_env.py로 받아야 한다. 저장소 비밀값에 둬야 하는 값이면 "
            f"scripts/checks/workflow_secrets.py의 ALLOWED에 이유와 함께 등록할 것"
        )

    for name, reason in ALLOWED.items():
        if name not in found:
            violations.append(
                f"`{name}`이 허용 목록에 있는데 어느 워크플로도 쓰지 않는다({reason}) — "
                f"쓰지 않게 됐으면 목록에서 지우고 저장소 비밀값도 함께 정리할 것"
            )
    return violations
