"""저장소가 기대하는 비밀값 키가 Infisical에 다 있는지 검사하는 CLI.

왜 필요한가: 비밀값의 단일 출처가 Infisical이 되면, **키 하나가 빠져도 아무것도 터지지 않는다.**
그 키를 요구하는 기능만 조용히 꺼진 채 배포가 성공한다(수집 소스가 빠지거나 정제가 멈추는 식).
실제로 이 검사를 처음 돌렸을 때 `.env.example`에 있는 키 하나가 Infisical에 없었다.

판정 기준과 "비어 있는 것이 정상인 키" 목록은 `scripts/checks/infisical_parity.py`가 소유한다.
**자격증명이 없으면 건너뛴다** — 포크 PR에는 자격증명이 없고, 그 상태가 정상이다.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.checks.infisical_parity import CHECKED_ENVIRONMENTS, find_violations  # noqa: E402
from scripts.console import force_utf8_output  # noqa: E402
from scripts.infisical import Credentials, InfisicalError  # noqa: E402
from src.shared.config.settings import get_settings  # noqa: E402

force_utf8_output()


def main() -> int:
    settings = get_settings()
    credentials = Credentials(
        project_id=settings.infisical_project_id,
        client_id=settings.infisical_client_id,
        client_secret=settings.infisical_client_secret,
    )
    if not credentials.configured:
        print("[check_infisical_parity] 자격증명이 없어 건너뛴다")
        return 0

    repo_root = Path(__file__).resolve().parents[1]
    try:
        violations = find_violations(repo_root, credentials)
    except InfisicalError as error:
        print(f"[check_infisical_parity] 조회 실패: {error}", file=sys.stderr)
        return 1

    if not violations:
        print(
            f"[check_infisical_parity] 위반 없음 (검사한 환경: {', '.join(CHECKED_ENVIRONMENTS)})"
        )
        return 0
    print(f"[check_infisical_parity] 위반 {len(violations)}건 발견:", file=sys.stderr)
    for violation in violations:
        print(f"  - {violation}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
