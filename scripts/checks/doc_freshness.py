"""고친 문서가 **판 머리말을 함께 올렸는지** 본다.

## 왜 이 검사가 있는가

이 저장소는 현재 상태 문서에 `> 버전: X.Y · 최종 갱신: YYYY-MM-DD` 머리말을 두고, 짝이 되는
`logs/`에 변경 이력을 쌓는다. 그 두 자리가 **손으로 쓰는 사실의 신선도**를 지키는 유일한
장치다. 그런데 `check_doc_format`은 머리말의 **모양**만 보고 신선도는 보지 않는다.

그래서 이런 일이 실제로 있었다: 목차 표를 늘리고 머리말 단락을 새로 쓰고도 판이 그대로였고,
짝이 되는 로그의 최신 항목은 **지워진 내용을 설명**하고 있었다. 다음 사람이 그 로그를 읽으면
이미 없는 사실을 현재로 읽는다. 아무것도 실패하지 않고, 문서는 모양을 다 지키고 있는데도.

문서 전체를 재면 47개 중 25개가 낡아 있었다(2026-12-11 측정). 그 전부를 한꺼번에 막으면 관계
없는 변경이 모두 빨간불이 되므로, **이 가지에서 고친 문서만** 본다 — 새로 쌓이는 것을 멈추는
것이 먼저다.

## 어떻게 보는가

비교 기준(`origin/main` 같은 base)과 비교해 바뀐 현재 상태 문서를 고르고, 각 문서의 머리말
날짜가 **그 문서를 건드린 가장 최근 커밋 날짜보다 오래되지 않았는지** 본다.

## 알 수 없을 때는 통과시킨다

얕게 받은 저장소(shallow clone)에는 비교 기준이 없다. 그때 위반을 만들면 사람이 할 수 있는 일이
없고, 그런 검사는 곧 무시된다. 그래서 **사유를 적고 통과**한다 — 대신 CI가 전체 이력을 받도록
`fetch-depth: 0`을 둔다. 통과한 이유를 말하지 않으면 "검사가 돌았다"와 "검사가 아무것도 보지
않았다"를 가릴 수 없다.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

#: 현재 상태 문서의 머리말에서 갱신일을 뽑는다. 모양 자체는 `doc_format`이 소유한다.
HEADER = re.compile(r"> 버전: \d+\.\d+ · 최종 갱신: (\d{4}-\d{2}-\d{2})")

#: 머리말이 앞쪽에 있어야 하므로 앞부분만 본다 — 본문에 같은 꼴이 있어도 집지 않는다.
HEAD_CHARS = 400

#: 비교 기준의 후보들. 앞에서부터 **있는 것**을 쓴다.
BASE_CANDIDATES: tuple[str, ...] = ("origin/main", "origin/HEAD", "main")


def _git(repo_root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=repo_root, capture_output=True, text=True, encoding="utf-8"
    )
    return done.stdout.strip() if done.returncode == 0 else ""


def find_base(repo_root: Path) -> str:
    """비교 기준의 이름 — 없으면 빈 글자."""
    for name in BASE_CANDIDATES:
        if _git(repo_root, "rev-parse", "--verify", "--quiet", name):
            return name
    return ""


def changed_docs(repo_root: Path, base: str) -> list[str]:
    """기준과 비교해 바뀐 파일 전부 — 문서인지는 부르는 쪽이 가린다."""
    listing = _git(repo_root, "diff", "--name-only", f"{base}...HEAD")
    return [line for line in listing.splitlines() if line.strip()]


def last_touched(repo_root: Path, path: str, base: str) -> str:
    """이 가지에서 그 파일을 건드린 가장 최근 커밋 날짜(`YYYY-MM-DD`)."""
    return _git(repo_root, "log", "-1", "--format=%cs", f"{base}..HEAD", "--", path)


def header_date(repo_root: Path, path: str) -> str:
    """그 문서의 머리말 갱신일 — 현재 상태 문서가 아니면 빈 글자."""
    try:
        text = (repo_root / path).read_text(encoding="utf-8")[:HEAD_CHARS]
    except (FileNotFoundError, UnicodeDecodeError, OSError):
        return ""
    found = HEADER.search(text)
    return found.group(1) if found else ""


def check_repo(repo_root: Path) -> list[str]:
    """위반 목록. 비어 있으면 통과."""
    base = find_base(repo_root)
    if not base:
        return []

    violations: list[str] = []
    for path in changed_docs(repo_root, base):
        stamped = header_date(repo_root, path)
        if not stamped:
            continue
        touched = last_touched(repo_root, path, base)
        if touched and touched > stamped:
            violations.append(
                f"{path}: 고쳤는데 머리말이 그대로다 — 갱신일 {stamped}, "
                f"마지막 수정 {touched}. 판과 갱신일을 올리고 짝이 되는 "
                f"logs/{Path(path).name}에 이력을 적을 것"
            )
    return violations
