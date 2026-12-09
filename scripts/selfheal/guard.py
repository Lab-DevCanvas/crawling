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


def _blocks(diff: str) -> dict[str, list[str]]:
    """파일별 diff 줄들. 어느 파일에서 무엇을 지웠는지 보기 위해 가른다."""
    blocks: dict[str, list[str]] = {}
    current = ""
    for line in diff.splitlines():
        header = _DIFF_HEADER.match(line)
        if header:
            current = header.group("path").strip()
            blocks.setdefault(current, [])
            continue
        if line.startswith("--- ") or line.startswith("diff --git"):
            continue
        if current:
            blocks[current].append(line)
    return blocks


def _deletes_a_file(diff: str) -> bool:
    """파일을 지우는 diff인지.

    `+++ /dev/null`로 드러난다. 이것을 보지 않으면 **삭제가 어떤 검사도 거치지 않는다** —
    지워진 파일은 `+++ b/…` 머리말을 갖지 않으므로 파일별 블록이 비고, 그 빈 블록은
    "지운 줄이 없다"로 읽힌다. 실제로 시험 파일 하나를 지우는 수정안이 통과했다.
    """
    return any(line.strip() == "+++ /dev/null" for line in diff.splitlines())


def _removes_lines(lines: list[str]) -> bool:
    return any(line.startswith("-") and not line.startswith("---") for line in lines)


def judge(diff: str) -> Judgement:
    """수정안 하나를 판정한다. **부분 허용은 없다.**"""
    files = changed_files(diff)
    blocks = _blocks(diff)
    reasons: list[str] = []

    if not files:
        reasons.append("손대는 파일을 읽지 못했다 — diff가 아니거나 비어 있다")

    if _deletes_a_file(diff):
        reasons.append(
            "파일을 지운다 — 지우기는 받지 않는다. 시험 하나를 지우면 이 루프의 유일한 관문이"
            " 사라지고, 그 사라짐은 초록으로 보인다"
        )

    for path in files:
        if ".." in pathlib.PurePosixPath(path).parts or path.startswith("/"):
            reasons.append(f"{path}: 저장소를 벗어나는 경로다")
        if not any(path.startswith(prefix) for prefix in ALLOWED_PREFIXES):
            reasons.append(
                f"{path}: 손댈 수 있는 자리가 아니다 — 허용된 곳: {', '.join(ALLOWED_PREFIXES)}"
            )
        for forbidden, why in FORBIDDEN_FILES:
            if path == forbidden:
                reasons.append(f"{path}: 건드릴 수 없는 파일 — {why}")
        if path.startswith("tests/") and not pathlib.PurePosixPath(path).name.startswith(
            TEST_FILE_PREFIX
        ):
            reasons.append(
                f"{path}: 시험 자리에서는 `{TEST_FILE_PREFIX}`로 시작하는 파일만 만들 수 있다"
                " — 그 밖의 파일은 시험 전체의 동작을 바꾼다"
            )
        for folder, name_prefix, why in FORBIDDEN_FILENAMES:
            if path.startswith(folder) and path[len(folder) :].startswith(name_prefix):
                reasons.append(f"{path}: 건드릴 수 없는 자리({folder}{name_prefix}…) — {why}")
        for prefix, why in FORBIDDEN_PREFIXES:
            if path.startswith(prefix):
                reasons.append(f"{path}: 건드릴 수 없는 자리({prefix}) — {why}")
        for prefix, why in APPEND_ONLY_PREFIXES:
            if path.startswith(prefix) and _removes_lines(blocks.get(path, [])):
                reasons.append(f"{path}: 기존 줄을 지우거나 고쳤다 — {why}")

    if len(files) > MAX_FILES:
        reasons.append(
            f"파일 {len(files)}개 — 상한 {MAX_FILES}개를 넘었다. "
            "이 규모는 고장 수정이 아니라 설계 변경이고, 그것은 사람의 일이다"
        )

    return Judgement(allowed=not reasons, files=files, reasons=tuple(reasons))
