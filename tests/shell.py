"""POSIX 셸 스크립트를 실제로 돌릴 수 있는 `bash`를 찾는 한 곳.

## 왜 이름으로 찾지 않는가

Windows에서 `bash`를 이름으로만 찾으면 **WSL의 bash가 먼저 잡힌다.** 그것은 Windows 경로의
스크립트를 열지 못해(`execvpe(/bin/bash) failed`) 스크립트가 멀쩡해도 그 테스트만 빨간불이 되고,
그래서 "돌 수 없는 환경"으로 판정해 건너뛰게 된다.

그런데 같은 기계에 **쓸 수 있는 bash(Git Bash)가 있었다.** 이름만 보고 판정한 탓에 셸 스크립트를
확인하는 테스트 둘이 사람의 기계에서 **한 번도 돌지 않았다.** 건너뛴 테스트는 초록으로 보이므로
아무도 알아채지 못한다.

그래서 **후보를 검증해서** 고른다 — 이 저장소의 실제 경로를 열 수 있는지 직접 물어본다.

## 왜 한 곳인가

같은 판정이 세 자리(단위 시험의 공용 설정, 배포 리허설)에서 필요하다. 베껴 두면 한쪽만 고쳐져
자리마다 다른 조건으로 건너뛴다 — 그러면 "왜 저기서는 돌고 여기서는 안 도는가"를 사람이 매번
다시 알아내야 한다.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]

#: 검증에 쓰는 파일 — 이 저장소에 항상 있는 셸 스크립트.
_PROBE = CRAWLING_ROOT / "scripts" / "should_deploy.sh"

#: 찾아볼 자리. `shutil.which`를 먼저 보지만 그 결과도 **검증을 통과해야** 쓴다.
_CANDIDATES = (
    "/usr/bin/bash",
    "/bin/bash",
    "C:/Program Files/Git/bin/bash.exe",
    "C:/Program Files/Git/usr/bin/bash.exe",
    "C:/Program Files (x86)/Git/bin/bash.exe",
)


def usable_bash() -> str | None:
    """이 저장소의 경로를 읽을 수 있는 bash의 경로. 없으면 `None`."""
    assert _PROBE.is_file(), f"탐침 파일이 없다: {_PROBE} — 이 판정이 공회전한다"

    for candidate in (shutil.which("bash"), *_CANDIDATES):
        if not candidate or not Path(candidate).exists():
            continue
        try:
            completed = subprocess.run(  # noqa: S603 - 인자를 목록으로 넘긴다
                [candidate, "-c", f'test -f "{_PROBE.as_posix()}" && printf ok'],
                capture_output=True,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if completed.returncode == 0 and completed.stdout.strip() == b"ok":
            return candidate
    return None


def bash_path(path: Path | str) -> str:
    """그 bash가 **실제로 열 수 있는** 꼴의 경로 문자열.

    왜 필요한가: `Path.as_posix()`는 Windows에서 `C:/Users/...`를 준다. 그 꼴이 `PATH`에서
    탐색되는지는 **bash를 어디서 띄웠는지에 달려 있다** — bash 부모에서 띄우면 탐색되고,
    파이썬이 직접 띄우면 탐색되지 않는다. 그래서 같은 명령이 명령줄에서는 되고 시험에서는 안
    되며, 그때 대역이 아니라 **진짜 명령이 실행된다.** 이 저장소에서 실제로 두 번 그 일이
    일어나 실제 클라우드를 호출했다(둘 다 읽기였고 권한 거부·없는 프로젝트로 끝났다).

    `/c/...` 꼴은 두 경우 모두 탐색된다. Linux에서는 `as_posix()`가 이미 맞는 꼴이므로 그대로
    돌려준다.
    """
    text = Path(path).as_posix()
    drive = re.match(r"^([A-Za-z]):/(.*)$", text)
    if not drive:
        return text
    return f"/{drive.group(1).lower()}/{drive.group(2)}"


def tool_directory(name: str) -> str:
    """그 도구가 사는 폴더를, bash가 `PATH`에 쓸 수 있는 꼴로.

    왜 필요한가: 셸 스크립트를 대역과 함께 돌릴 때 `PATH`를 **좁힌다** — 물려받은 `PATH`를
    쓰면 대역을 못 찾았을 때 그 뒤의 **진짜 명령이 실행된다**(실제로 그렇게 실제 클라우드를
    호출했다). 그런데 좁히면 스크립트가 정당하게 쓰는 도구도 함께 사라진다. 예를 들어 Windows의
    `git`은 POSIX 기본 경로에 없다.

    그래서 **필요한 도구만 이름으로 집어** 그 자리를 더한다. 없으면 거절한다 — 조용히 빼면
    "그런 명령이 없다"로 실패하고, 그 실패를 스크립트의 결함으로 읽게 된다.
    """
    found = shutil.which(name)
    assert found, f"`{name}`을 찾지 못했다 — 리허설이 쓸 도구가 없다"
    return bash_path(Path(found).parent)
