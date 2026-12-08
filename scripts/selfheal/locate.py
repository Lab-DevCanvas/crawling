"""역추적에서 **손댈 파일**을 집는다 — 모델 없이.

## 무엇을 돌려주는가

역추적 글(알림 첨부나 작업 로그에 있는 그대로)에서 이 저장소의 파일만 골라, **터진 자리에
가까운 순서**로 돌려준다. 바깥 라이브러리의 틀은 버린다 — 고칠 수 있는 것은 이 저장소의
코드뿐이고(설계안 D-4), 남의 코드를 목록에 섞으면 그 목록을 사람이 다시 걸러야 한다.

## 왜 마지막 틀이 먼저인가

예외는 가장 깊은 자리에서 터지고, 역추적은 그 자리를 마지막에 적는다. 원인이 더 위에 있는
경우도 많지만, 그때도 **읽기 시작할 자리**는 터진 자리다. 그래서 역순으로 돌려주고 경로
전체를 함께 들고 있는다.

## 왜 저장소에 있는 파일만 남기는가

역추적은 그 기계의 절대 경로를 적는다. 그 경로가 이 저장소의 파일을 가리키는지는 **파일이
실제로 있는지**로 판단한다 — 글자만 보고 맞추면 이름이 같은 남의 파일을 집는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

#: 파이썬 역추적의 틀 한 줄. `File "경로", line 12, in 함수`.
#:
#: `re.M`이 필요하다 — 없으면 `^`가 **글 전체의 처음**에만 맞아, 역추적의 첫 줄("Traceback
#: (most recent call last):") 때문에 아무 칸도 집지 못한다. 실제로 그 상태를 겪었다.
_FRAME = re.compile(r'^\s*File "(?P<path>[^"]+)", line (?P<line>\d+), in (?P<name>\S+)', re.M)

#: 요약 알림이 쓰는 짧은 꼴 — `경로:줄 함수`. 전문이 없고 요약만 남은 경우에 쓴다.
_SHORT = re.compile(r"(?P<path>[\w./\-]+\.py):(?P<line>\d+)\s+(?P<name>\S+)")

#: 이 저장소에서 고칠 수 있는 뿌리. 인프라·배포 설정은 자동 수정 대상이 아니다(설계안 D-4).
FIXABLE_ROOTS: tuple[str, ...] = ("src", "scripts", "dags", "migrations")


@dataclass(frozen=True)
class Frame:
    """역추적의 한 칸 — 저장소 기준 상대 경로로 바꾼 것."""

    path: str
    line: int
    function: str

    @property
    def fixable(self) -> bool:
        return self.path.split("/")[0] in FIXABLE_ROOTS

    @property
    def label(self) -> str:
        return f"{self.path}:{self.line} {self.function}"


def _relative(raw: str, repo_root: Path) -> str | None:
    """역추적이 적은 경로를 저장소 기준으로 바꾼다. 이 저장소의 파일이 아니면 `None`."""
    text = raw.replace("\\", "/")
    parts = text.split("/")
    for index, part in enumerate(parts):
        if part in FIXABLE_ROOTS:
            candidate = "/".join(parts[index:])
            if (repo_root / candidate).is_file():
                return candidate
    return None


def frames(traceback_text: str, repo_root: Path) -> list[Frame]:
    """역추적에 나온 이 저장소의 칸들 — **터진 자리부터** 거슬러.

    같은 자리가 여러 번 나오는 경우(재귀)는 한 번만 남긴다 — 사람이 볼 목록이고, 같은 줄이
    열 번 적힌 목록은 열 칸을 읽게 만든다.
    """
    found: list[Frame] = []
    for pattern in (_FRAME, _SHORT):
        for match in pattern.finditer(traceback_text):
            relative = _relative(match.group("path"), repo_root)
            if relative is None:
                continue
            found.append(
                Frame(path=relative, line=int(match.group("line")), function=match.group("name"))
            )
        if found:
            break

    seen: set[tuple[str, int]] = set()
    unique: list[Frame] = []
    for frame in reversed(found):
        key = (frame.path, frame.line)
        if key in seen:
            continue
        seen.add(key)
        unique.append(frame)
    return unique


def suspects(traceback_text: str, repo_root: Path) -> list[str]:
    """손댈 파일 — 터진 자리부터, 중복 없이. 고칠 수 없는 뿌리는 뺀다."""
    ordered: list[str] = []
    for frame in frames(traceback_text, repo_root):
        if frame.fixable and frame.path not in ordered:
            ordered.append(frame.path)
    return ordered


#: 역추적에서 **검색어로 쓸 만한** 이름의 최소 길이. 짧은 이름(`get`, `db`)은 저장소 어디에나
#: 있어 검색 결과가 전부가 된다.
MIN_KEYWORD = 4

#: 길이는 되지만 **어느 모듈에나 있는** 이름. 검색어로 쓰면 결과가 저장소 전체가 되어, 좁히는
#: 일을 하지 않는다. 진입점·배선의 이름이라 역추적의 윗칸에 거의 항상 나온다.
TOO_COMMON: frozenset[str] = frozenset({"main", "send", "run", "wrapper", "inner", "handler"})


def keywords(traceback_text: str, repo_root: Path) -> list[str]:
    """이 사고를 다른 자리에서 찾을 때 쓸 말 — 함수 이름과 예외의 종류.

    모델을 쓰지 않는 이유가 여기서 가장 또렷하다: 역추적이 이미 **정확한 식별자**를 들고 있다.
    모델에 "무엇을 검색할까"를 물으면 그 이름을 다시 지어내게 하는 일이 된다.
    """
    names = [
        frame.function
        for frame in frames(traceback_text, repo_root)
        if (
            len(frame.function) >= MIN_KEYWORD
            and frame.function not in TOO_COMMON
            and not frame.function.startswith("<")
        )
    ]
    kinds = re.findall(r"^(\w*(?:Error|Exception))\b", traceback_text, re.M)
    ordered: list[str] = []
    for word in [*names, *kinds]:
        if word not in ordered:
            ordered.append(word)
    return ordered
