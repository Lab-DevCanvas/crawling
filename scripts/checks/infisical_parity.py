"""저장소가 기대하는 비밀값 키가 Infisical에 다 있는지 판정한다.

역할/범위: 비밀값의 단일 출처가 Infisical이 되면 **키 하나가 빠져도 아무것도 터지지 않는다.**
그 키를 요구하는 기능만 조용히 꺼진 채 배포가 성공한다 — 수집 소스 하나가 빠지거나, 정제 배치가
돌지 않거나, 관계형 저장소 쓰기가 멈춘 상태로. 전부 "실패"가 아니라 "조용한 축소"로 나타나서
사람이 알아채기 어렵다. 그래서 기계가 본다.

**기대하는 키의 단일 출처는 `.env.example`이다.** 그 파일은 이미 `Settings` 필드와 1:1로 맞춰져
있고(그 규칙은 `docs/secrets-and-config.md`가 소유한다), 주석 처리된 줄은 기본값을 쓰는 선택
항목이라 Infisical에 없어도 된다. 목록을 여기 또 적지 않는 이유는 두 벌이 되면 어긋나기 때문이다.
"""

from __future__ import annotations

import re
from pathlib import Path

from scripts.infisical import Credentials, fetch_secrets, login, missing_keys

#: 검사하는 환경. 로컬 개발과 배포 서버가 쓰는 둘만 본다 — 쓰지 않는 환경이 비어 있는 것은
#: 문제가 아니고, 그것까지 위반으로 보면 검사가 늘 빨간불이 된다.
CHECKED_ENVIRONMENTS: tuple[str, ...] = ("dev", "prod")

#: 비어 있는 것이 **지금은 정상**인 키와 그 이유.
#:
#: 이유를 함께 적게 한 것은 "임시로 넣어 둔 예외"가 영구히 남는 것을 막기 위함이다. 값을 구하면
#: Infisical에 넣고 여기서 지운다 — 지우지 않으면 그 키가 빠진 것을 검사가 영원히 눈감아 준다.
DECLARED_ABSENT: dict[str, str] = {
    "ANTHROPIC_API_KEY": (
        "AI 호출 수단을 아직 구하지 못했다. 비어 있으면 정제 배치가 꺼진 채로 수집만 돈다 — "
        "값을 구하면 Infisical에 넣고 이 항목을 지울 것"
    ),
}

#: `.env.example`에서 "주석 처리되지 않은" 키만 뽑는다.
_ACTIVE_KEY = re.compile(r"^([A-Z][A-Z0-9_]*)=", re.MULTILINE)

#: 부트스트랩 자격증명은 Infisical에 있을 수 없다 — 그것을 받으려면 이 값들이 먼저 필요하다.
_BOOTSTRAP_PREFIX = "INFISICAL_"


def expected_keys(repo_root: Path) -> set[str]:
    """Infisical에 있어야 하는 키 이름."""
    text = (repo_root / ".env.example").read_text(encoding="utf-8")
    return {key for key in _ACTIVE_KEY.findall(text) if not key.startswith(_BOOTSTRAP_PREFIX)}


def find_violations(repo_root: Path, credentials: Credentials) -> list[str]:
    expected = expected_keys(repo_root)
    token = login(credentials)
    violations: list[str] = []
    for environment in CHECKED_ENVIRONMENTS:
        present = set(fetch_secrets(token, credentials.project_id, environment))
        for key in missing_keys(expected, present, DECLARED_ABSENT):
            violations.append(
                f"환경 '{environment}'에 `{key}`가 없다 — "
                f".env.example이 요구하는 키다. Infisical에 넣거나, 비어 있는 것이 정상이면 "
                f"scripts/checks/infisical_parity.py의 DECLARED_ABSENT에 이유와 함께 등록할 것"
            )
    return violations
