"""배포 서버 주소가 저장소 안에서 한 값으로 유지되는지 검사한다.

역할/범위: **API 베이스 URL**은 여러 곳이 각자 들고 있다 — 설정 기본값, SDK 기본 주소, 상시
검증 워크플로, 예시 환경 파일, 그리고 그것들의 단일 출처라고 선언한 문서 표. 한 곳을 빠뜨리면 그
자리만 조용히 죽는데, 가장 나쁜 자리는 패키지로 배포되는 SDK의 기본 주소다 — 그쪽은 FE가 설치한
뒤에 드러난다. 그 주소는 지금 고정이지만, 이름으로 옮기는 날 같은 종류의 어긋남이 다시 생긴다.

문서가 "여기가 단일 출처"라고 선언해 두는 것만으로는 빠뜨림을 막지 못한다(실제로 그 표가 드는
파일 목록이 이미 실제와 달랐다). 그래서 **문서 표의 값을 기준으로** 나머지가 같은지 기계가 본다.

## 기계가 하나가 아니다

기계가 셋이 되면서 그 문서는 **다른 기계의 주소도** 적는다(오케스트레이터 화면). 그래서 "그
문서에 주소가 하나만 있어야 한다"로는 판정할 수 없다 — 그 조건은 기계를 늘리는 순간 거짓이 되고,
그러면 검사기가 정상 상태를 위반으로 부른다.

규칙을 좁혀서 다시 적는다: **주소를 선언하는 문서는 그 하나이고, 그 밖의 자리는 그중 API 주소만
들 수 있다.** 그래서 기준값은 이름이 붙은 줄(`API 베이스 URL`)에서 읽고, 그 문서 자신은 값이
여럿이어도 괜찮다.

검사하는 것:
  1. 단일 출처 문서가 API 주소를 **한 줄에 하나로** 적는가.
  2. 그 밖의 자리가 전부 그 주소를 쓰는가.
  3. 주소를 든 파일이 선언 목록과 일치하는가 — 새 자리가 생기면 등록하게 만든다.

검사 대상은 **git이 추적하는 파일**이다 — 아직 `git add`하지 않은 새 파일은 보이지 않으므로,
새 파일을 만든 직후 손으로 돌리면 통과했다가 커밋 뒤 CI에서 걸릴 수 있다(실제로 그렇게 걸렸다).
pre-commit은 스테이지된 상태에서 돌므로 그쪽에서는 잡힌다.

`logs/`는 대상이 아니다. 이력은 그때의 사실을 적은 것이므로 주소가 바뀌어도 고쳐서는 안 된다.
"""

from __future__ import annotations

import ipaddress
import re
import subprocess
from pathlib import Path

#: 주소가 들어 있어도 되는 자리와 그 이유. 새 자리를 더하면 여기도 등록해야 한다.
DECLARED_SOURCES: dict[str, str] = {
    "docs/deployment-gcp.md": "단일 출처로 선언된 표. 다른 자리는 이 값을 따라간다",
    "src/shared/config/settings.py": "설정 기본값 — 주입이 없을 때 쓰는 값",
    "sdk/src/config.ts": "패키지로 배포되는 SDK의 기본 접속 주소",
    ".github/workflows/server-verify.yml": "상시 검증이 두드릴 대상",
    ".env.example": "예시 환경 파일",
}

#: 이력 문서는 그때의 사실을 적은 것이라 고치지 않는다.
EXEMPT_PREFIXES: tuple[str, ...] = ("logs/",)

_ADDRESS = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}:\d{2,5}\b")
_SINGLE_SOURCE_DOC = "docs/deployment-gcp.md"

#: 기준값을 읽는 줄의 이름. 이 이름이 사라지면 검사기가 멈춘다 — 조용히 통과하지 않는다.
_API_ROW_LABEL = "API 베이스 URL"


def tracked_files(repo_root: Path) -> list[str]:
    output = subprocess.run(
        ["git", "ls-files"], cwd=repo_root, capture_output=True, text=True, check=True
    ).stdout
    return [line for line in output.splitlines() if line]


#: 예시 전용으로 예약된 주소 범위(RFC 5737 TEST-NET). 문서가 "이런 모양은 등록되지 않는다"를
#: 보여 주려면 주소 하나를 적어야 하고, 그 자리에 실제 주소를 쓰면 **그것이 복사돼 퍼진다.**
#: 그래서 예약 범위를 쓰고, 검사기는 그 범위를 배포 주소로 세지 않는다.
_EXAMPLE_RANGES = (
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
)


def _is_real_server(host: str) -> bool:
    address = ipaddress.ip_address(host)
    if address.is_loopback or address.is_unspecified:
        return False
    return not any(address in network for network in _EXAMPLE_RANGES)


def addresses_in(text: str) -> set[str]:
    return {value for value in _ADDRESS.findall(text) if _is_real_server(value.split(":")[0])}


def declared_address(repo_root: Path) -> str | None:
    """단일 출처 문서의 `API 베이스 URL` 줄이 적은 주소. 하나로 정해지지 않으면 None.

    문서 전체에서 찾지 않는 이유는 머리말에 있다 — 그 문서는 다른 기계의 주소도 적는다.
    """
    for line in (repo_root / _SINGLE_SOURCE_DOC).read_text(encoding="utf-8").splitlines():
        if _API_ROW_LABEL not in line:
            continue
        found = addresses_in(line)
        if len(found) == 1:
            return found.pop()
    return None


def find_violations(repo_root: Path) -> list[str]:
    violations: list[str] = []

    expected = declared_address(repo_root)
    if expected is None:
        violations.append(
            f"{_SINGLE_SOURCE_DOC}: `{_API_ROW_LABEL}` 줄에서 주소를 하나로 읽을 수 없다 — "
            f"그 줄이 없거나 주소가 여러 개다"
        )
        return violations

    holders: dict[str, set[str]] = {}
    for relative in tracked_files(repo_root):
        if relative.startswith(EXEMPT_PREFIXES):
            continue
        path = repo_root / relative
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        found = addresses_in(text)
        if found:
            holders[relative] = found

    for relative, found in sorted(holders.items()):
        # 단일 출처 문서는 기계 목록을 소유하므로 여러 주소를 적는다 — 머리말 참고.
        wrong = (
            []
            if relative == _SINGLE_SOURCE_DOC
            else sorted(address for address in found if address != expected)
        )
        if wrong:
            violations.append(
                f"{relative}: 주소가 단일 출처와 다르다 — {', '.join(wrong)} "
                f"(단일 출처 {_SINGLE_SOURCE_DOC}: {expected})"
            )
        if relative not in DECLARED_SOURCES:
            violations.append(
                f"{relative}: 서버 주소를 들고 있는데 선언 목록에 없다 — "
                f"scripts/checks/server_address.py의 DECLARED_SOURCES에 이유와 함께 등록할 것"
            )

    for relative, reason in DECLARED_SOURCES.items():
        if relative not in holders:
            violations.append(
                f"{relative}: 선언 목록에 있는데 주소를 들고 있지 않다({reason}) — "
                f"그 자리가 더 이상 주소를 갖지 않으면 목록에서 지울 것"
            )

    return violations
