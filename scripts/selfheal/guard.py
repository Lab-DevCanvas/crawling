"""자동 수정안이 **건드려도 되는 것만 건드렸는가.** 글이 아니라 코드로 막는다.

자동 수정 루프에서 유일한 관문은 "시험이 통과했다"다(`docs/self-healing-plan.md` §4). 그래서
그 관문이 무력화되는 길을 먼저 막아야 한다 — 막지 않으면 루프는 **고장을 고치는 것보다 시험을
지우는 것이 쉽다**는 것을 배운다. 그러면 초록불만 남고 고장은 그대로다.

설계안의 안전 경계 중 네 개가 여기서 강제된다. 나머지(한 번에 하나·플래핑 차단·끄는 스위치)는
루프를 **돌리는 쪽**의 일이라 이 모듈이 아니다.

| 경계 | 이 모듈이 보는 것 |
|---|---|
| S-1 시험·관문 불변 | `tests/`의 기존 줄을 지우거나 고치지 않았는가, 검사기·커버리지 하한을 건드리지 않았는가 |
| S-2 스키마·데이터 변경 금지 | 마이그레이션·지속 타입·선언 파일을 건드리지 않았는가 |
| S-3 자기 자신을 고치지 않는다 | 이 루프의 코드(`scripts/selfheal/`·그 진입점)를 건드리지 않았는가 |
| S-4 인시던트당 상한 | 파일 수가 상한을 넘지 않았는가 |

## 왜 통째로 거절하는가

한 수정안에서 **허용된 부분만 골라 적용하지 않는다.** 고른 반쪽은 아무도 설계하지 않은 변경이고,
그것이 시험을 통과하면 "통과했다"가 뜻을 잃는다. 수정안은 전부 받거나 전부 버린다.

## 왜 `tests/`에 **추가**는 허용하는가

고장을 재현하는 시험을 함께 내는 것은 좋은 수정의 모양이다. 그래서 새 파일을 더하는 것과
기존 파일에 **줄을 더하는 것**은 허용하고, 기존 줄을 **지우거나 고치는 것**은 막는다. 그 구별은
diff가 들고 있다 — 지움(`-`)이 있는가로 본다.
"""

from __future__ import annotations

import pathlib
import re
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

#: 어떤 이유로도 건드릴 수 없는 자리. 접두사로 본다.
#:
#: 각 줄의 근거는 위 표에 있다. 이 목록을 "지금 당장 필요한 것"보다 넓게 잡는 쪽을 택했다 —
#: 좁게 잡아 빠뜨린 자리는 **그 자리가 실제로 수정될 때까지** 드러나지 않는다.
FORBIDDEN_PREFIXES: Final[tuple[tuple[str, str], ...]] = (
    ("scripts/checks/", "검사 관문의 규칙 — 관문을 느슨하게 하는 것이 고장을 고치는 것보다 쉽다"),
    ("scripts/selfheal/", "이 루프 자신 — 자기수정은 폭주의 가장 짧은 길이다"),
    ("migrations/", "스키마 변경 — 되돌릴 수 없는 종류다"),
    ("src/core/types/persistence/", "저장 모양 — 쌓인 문서와 어긋나면 되돌리기 어렵다"),
    (".github/workflows/", "관문이 도는 자리 — 여기서 한 줄이면 모든 관문이 사라진다"),
    ("pyproject.toml", "커버리지 하한과 린터 설정이 여기 있다"),
    ("deploy/", "배포·인프라 설정 — 자동 수정 범위 밖이다(설계안 D-4)"),
)

#: 폴더는 열려 있지만 **이름이 그렇게 시작하는 파일**은 막는 자리. `(폴더, 이름 접두사, 이유)`.
#:
#: 폴더와 이름을 쪼개 둔 이유: 둘을 붙인 반쪽짜리 글자(폴더 + 이름 접두사)를 그대로 적으면,
#: "문서·주석이 인용한 저장소 경로가 실재하는가"를 보는 검사가 그것을 없는 파일 인용으로 읽는다.
FORBIDDEN_FILENAMES: Final[tuple[tuple[str, str, str], ...]] = (
    ("scripts/", "check_", "검사 관문의 진입점 — 관문을 느슨하게 하는 쪽이 늘 더 쉽다"),
)

#: **손댈 수 있는 자리.** 여기 없는 경로는 전부 거절한다.
#:
#: 거부 목록만으로는 안 되는 이유를 실제로 측정했다 — 거부 목록을 통과한 것들:
#: `requirements.txt`(의존성 추가 → 다음 이미지에 들어간다), `Dockerfile`, `alembic.ini`,
#: 워크플로 폴더 밖의 액션 정의(막힌 것은 워크플로뿐이었다), `scripts/orchestration/notifications.py`
#: (루프가 자기 보고 경로를 고친다), `src/shared/secret_scrub.py`(가리기를 없애면 모든 로그가
#: 비밀값을 싣는다), 그리고 `../../../home/user/.bashrc`(경로 탈출).
#:
#: 금지할 것은 **끝이 없고** 손댈 곳은 작다. 그래서 작은 쪽을 적는다.
ALLOWED_PREFIXES: Final[tuple[str, ...]] = (
    "src/collectors/",
    "src/core/services/",
    "src/core/types/",
    "src/infra/",
    "src/api/",
    "src/shared/",
    "scripts/marketing/",
    "scripts/orchestration/",
    "tests/",
)

#: 허용 자리 안에서도 막는 **파일**. 자리를 열면 함께 열리는 것들이다.
#:
#: `secret_scrub`은 모든 로그의 가리기를 소유하고, `notifications`는 이 루프가 사람에게
#: 말하는 유일한 길이다 — 둘 중 하나를 고치면 루프가 **자기 감시를 끄는** 일이 된다.
FORBIDDEN_FILES: Final[tuple[tuple[str, str], ...]] = (
    ("src/shared/secret_scrub.py", "모든 로그의 비밀값 가리기 — 없애면 전부가 새어 나간다"),
    (
        "scripts/orchestration/notifications.py",
        "루프가 사람에게 말하는 유일한 길 — 자기 감시를 끄는 길이기도 하다",
    ),
    ("tests/conftest.py", "시험 전체의 조립 — 여기 한 줄이면 수집이 멈춘다"),
)

#: 기존 줄을 지우거나 고칠 수 없는 자리. 더하는 것은 허용한다.
APPEND_ONLY_PREFIXES: Final[tuple[tuple[str, str], ...]] = (
    ("tests/", "시험은 불변 — 재현 시험을 **더하는** 것은 허용한다"),
)

#: 시험 자리에서 **새로 만들 수 있는 파일의 이름**. 이름이 이렇게 시작하지 않는 파일은
#: 더하는 것도 막는다.
#:
#: 왜 필요한가: "`tests/` 아래는 더하기만 허용"은 안전하지 않다. 이미 있는
#: `tests/conftest.py`에 한 줄을 **더하기만** 해도 수집이 통째로 멈춘다
#: (`collect_ignore_glob = ["*"]`). 그러면 이 루프의 유일한 관문인 "시험이 통과했다"가
#: 참이 되면서 고장은 그대로 남는다.
TEST_FILE_PREFIX: Final = "test_"

#: 인시던트 하나에서 바꿀 수 있는 파일 수(S-4). 넘으면 중단하고 사람을 부른다 — 열 파일을
#: 넘는 수정은 "이 고장을 고치는 일"이 아니라 설계 변경이고, 그것은 사람의 일이다.
MAX_FILES: Final = 10

#: git에게 diff를 읽어 달라고 기다리는 시간(초). 넘으면 거절한다.
GIT_TIMEOUT_SECONDS: Final = 20

_DIFF_HEADER = re.compile(r"^\+\+\+ b/(?P<path>.+)$", re.M)
_OLD_HEADER = re.compile(r"^--- a/(?P<path>.+)$", re.M)


@dataclass(frozen=True)
class Judgement:
    """받을 수 있는가, 받을 수 없으면 무엇 때문인가."""

    allowed: bool
    files: tuple[str, ...]
    reasons: tuple[str, ...]

    @property
    def headline(self) -> str:
        if self.allowed:
            return f"받을 수 있다 — 파일 {len(self.files)}개"
        return f"받을 수 없다 — {len(self.reasons)}가지 이유"


@dataclass(frozen=True)
class Shape:
    """diff가 실제로 무엇을 하는가 — **적용할 도구가 읽은 대로.**"""

    #: 손대는 경로들. git이 정규화한 글자다.
    paths: tuple[str, ...]
    #: 지우거나 이름을 바꾸거나 권한을 바꾸거나 심볼릭 링크를 만드는가.
    structural: tuple[str, ...]
    #: 경로별로 **지운 줄 수**. git이 센 값이다.
    #:
    #: 직접 세지 않는 이유: 훅 본문에 `+++ b/<경로>`로 **읽히는 줄 하나를 더하면** 손으로 세는
    #: 쪽은 그 뒤의 삭제를 엉뚱한 파일로 돌린다. 그렇게 해서 시험의 단정문을 `assert True`로
    #: 바꾸는 수정안이 "더하기만 했다"로 통과했다 — 이 루프의 유일한 관문이 그 시험이다.
    deleted: Mapping[str, int]
    #: 읽지 못했으면 그 사유.
    unreadable: str


#: 경로 글자가 아니라 **파일의 성격**을 바꾸는 요약 줄들. git이 이 낱말로 적는다.
#:
#: 전부 거절하는 이유: 고장 하나를 고치는 최소 수정에 이런 것이 필요한 경우가 없고, 하나하나는
#: 관문을 통째로 지나가는 길이다 — 이름 바꾸기는 **삭제이면서** `+++ /dev/null`을 남기지
#: 않고(시험을 그렇게 치웠다), 권한 바꾸기는 검사 진입점을 실행 불가로 만들고, 심볼릭 링크는
#: 허용된 자리에 금지된 자리로 가는 문을 만든다.
STRUCTURAL_WORDS: Final[tuple[tuple[str, str], ...]] = (
    ("delete mode", "파일을 지운다"),
    ("rename", "파일 이름을 바꾼다 — 그것은 지우기이기도 하다"),
    ("mode change", "실행 권한을 바꾼다"),
    ("create mode 120000", "심볼릭 링크를 만든다"),
    ("create mode 160000", "하위 저장소를 끼워 넣는다"),
)


def read_shape(diff: str, *, repo_root: pathlib.Path | None = None) -> Shape:
    """diff를 **git으로** 읽는다.

    ## 왜 직접 읽지 않는가

    줄 단위 정규식으로 읽던 동안, 실제로 적용되는 것과 관문이 보는 것이 **달랐다.** 측정된
    통과 사례: `w/`처럼 다른 접두사를 쓰면 그 파일이 목록에서 사라지고(열한 개를 숨겼는데
    관문은 한 개로 셌다), 따옴표로 감싼 경로, 경로 뒤의 탭+날짜, 대소문자가 다른 경로,
    이중 슬래시, 이름 바꾸기, 권한만 바꾸기, 심볼릭 링크 만들기 — 전부 통과했고 `git apply`는
    전부 적용했다.

    **적용하는 쪽이 읽는 대로 읽어야 한다.** 그래서 같은 도구에게 묻는다.

    읽지 못하면 거절한다(`unreadable`) — 판정 불가를 허용으로 읽으면 관문이 조용히 꺼진다.
    """
    root = repo_root or pathlib.Path(__file__).resolve().parents[2]
    try:
        done = subprocess.run(
            ["git", "apply", "--numstat", "--summary", "-"],
            cwd=root,
            input=diff.encode(),
            capture_output=True,
            check=False,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return Shape((), (), {}, f"diff를 읽을 수 없다({type(error).__name__})")
    if done.returncode != 0:
        said = done.stderr.decode("utf-8", "replace").strip().splitlines()
        return Shape(
            (),
            (),
            {},
            f"git이 이 diff를 읽지 못했다: {said[0] if said else chr(63)}",
        )

    paths: list[str] = []
    structural: list[str] = []
    deleted: dict[str, int] = {}
    for line in done.stdout.decode("utf-8", "replace").splitlines():
        if not line:
            continue
        if line.startswith(" "):  # 요약 줄(`create mode …`, `rename …`)
            for word, why in STRUCTURAL_WORDS:
                if line.strip().startswith(word) or f" {word} " in line:
                    structural.append(f"{why} — git: {line.strip()}")
            continue
        fields = line.split("\t")
        if len(fields) >= 3 and fields[2]:
            if fields[2] not in paths:
                paths.append(fields[2])
            try:
                deleted[fields[2]] = deleted.get(fields[2], 0) + int(fields[1])
            except ValueError:
                # 이진 파일은 셈 자리에 `-`가 온다. 줄을 셀 수 없으니 **고친 것으로** 본다.
                deleted[fields[2]] = deleted.get(fields[2], 0) + 1
    return Shape(tuple(paths), tuple(structural), deleted, "")


def changed_files(diff: str) -> tuple[str, ...]:
    """diff가 손대는 파일들. 새 파일(`/dev/null` → b/…)도 포함한다."""
    found: list[str] = []
    for match in _DIFF_HEADER.finditer(diff):
        path = match.group("path").strip()
        if path not in found and path != "/dev/null":
            found.append(path)
    for match in _OLD_HEADER.finditer(diff):
        path = match.group("path").strip()
        if path not in found and path != "/dev/null":
            found.append(path)
    return tuple(found)


def _deletes_a_file(diff: str) -> bool:
    """파일을 지우는 diff인지.

    `+++ /dev/null`로 드러난다. 이것을 보지 않으면 **삭제가 어떤 검사도 거치지 않는다** —
    지워진 파일은 `+++ b/…` 머리말을 갖지 않으므로 파일별 블록이 비고, 그 빈 블록은
    "지운 줄이 없다"로 읽힌다. 실제로 시험 파일 하나를 지우는 수정안이 통과했다.
    """
    return any(line.strip() == "+++ /dev/null" for line in diff.splitlines())


def _path_problems(path: str, *, removed_lines: int) -> list[str]:
    """파일 하나를 받을 수 없는 이유 전부. 비어 있으면 손대도 되는 자리다."""
    reasons: list[str] = []
    # 대소문자를 접어 비교한다. 이 저장소의 개발 기계는 대소문자를 가리지 않는 파일
    # 체계이고, 거기서 `Secret_Scrub.py`는 **실제 파일을 고친다** — 글자만 다르다.
    folded = path.casefold()
    if ".." in pathlib.PurePosixPath(path).parts or path.startswith("/"):
        reasons.append(f"{path}: 저장소를 벗어나는 경로다")
    if not any(folded.startswith(prefix.casefold()) for prefix in ALLOWED_PREFIXES):
        reasons.append(
            f"{path}: 손댈 수 있는 자리가 아니다 — 허용된 곳: {', '.join(ALLOWED_PREFIXES)}"
        )
    for forbidden, why in FORBIDDEN_FILES:
        if folded == forbidden.casefold():
            reasons.append(f"{path}: 건드릴 수 없는 파일 — {why}")
    if path.startswith("tests/") and not pathlib.PurePosixPath(path).name.startswith(
        TEST_FILE_PREFIX
    ):
        reasons.append(
            f"{path}: 시험 자리에서는 `{TEST_FILE_PREFIX}`로 시작하는 파일만 만들 수 있다"
            " — 그 밖의 파일은 시험 전체의 동작을 바꾼다"
        )
    for folder, name_prefix, why in FORBIDDEN_FILENAMES:
        if folded.startswith(folder.casefold()) and folded[len(folder) :].startswith(
            name_prefix.casefold()
        ):
            reasons.append(f"{path}: 건드릴 수 없는 자리({folder}{name_prefix}…) — {why}")
    for prefix, why in FORBIDDEN_PREFIXES:
        if folded.startswith(prefix.casefold()):
            reasons.append(f"{path}: 건드릴 수 없는 자리({prefix}) — {why}")
    for prefix, why in APPEND_ONLY_PREFIXES:
        if folded.startswith(prefix.casefold()) and removed_lines > 0:
            reasons.append(f"{path}: 기존 줄을 지우거나 고쳤다 — {why}")
    return reasons


def judge(diff: str) -> Judgement:
    """수정안 하나를 판정한다. **부분 허용은 없다.**"""
    shape = read_shape(diff)
    files = shape.paths
    reasons: list[str] = []

    if shape.unreadable:
        reasons.append(shape.unreadable)
    elif not files:
        reasons.append("손대는 파일을 읽지 못했다 — diff가 아니거나 비어 있다")

    reasons.extend(shape.structural)

    if _deletes_a_file(diff):
        reasons.append(
            "파일을 지운다 — 지우기는 받지 않는다. 시험 하나를 지우면 이 루프의 유일한 관문이"
            " 사라지고, 그 사라짐은 초록으로 보인다"
        )

    for path in files:
        reasons.extend(_path_problems(path, removed_lines=shape.deleted.get(path, 0)))

    if len(files) > MAX_FILES:
        reasons.append(
            f"파일 {len(files)}개 — 상한 {MAX_FILES}개를 넘었다. "
            "이 규모는 고장 수정이 아니라 설계 변경이고, 그것은 사람의 일이다"
        )

    return Judgement(allowed=not reasons, files=files, reasons=tuple(reasons))
