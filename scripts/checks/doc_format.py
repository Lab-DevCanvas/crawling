"""
문서 헤더와 이력 로그 서식을 검사한다.

역할/범위: 이 저장소의 문서는 두 갈래이고 갈래마다 시작 형식이 다르다 — 현재 상태 문서는
버전·갱신일 두 줄로, 이력 로그는 대응 문서를 가리키는 인용 블록으로 시작한다. 서식 자체의
**규칙 본문은 `docs/README.md`가 소유**하고, 이 파일은 그 규칙을 기계가 확인할 수 있는 형태로만
옮긴다.

**왜 필요한가**: 이 규칙은 오래 사람 판단에만 걸려 있었고, 그 결과 항목 제목 서식이 흩어지고
날짜 역순이 열세 파일에서 깨졌다. 규칙이 문서에만 있고 그것을 확인하는 것이 없으면, 규율이
좋을 때는 지켜지고 바쁠 때는 안 지켜진다 — 그것은 규칙이 아니라 권고다.

**왜 이 형태인가**: 서식은 정규식으로 판정할 수 있고 판정이 모호하지 않다. 반대로 "이 문서가
소유해야 할 사실을 실제로 소유하는가" 같은 것은 기계가 판정할 수 없으므로 여기서 다루지 않는다.

## 검사 대상이 아닌 것과 그 이유

- **자동 생성 문서**: 손으로 고치지 않으므로 헤더 규격의 대상이 아니다. 드리프트 검사가 따로
  지킨다. 목록은 `GENERATED_DOCS`.
- **작업 서사 로그**: 대응 문서가 없고 날짜가 아니라 주제로 절을 나누는 기록이다. 날짜 역순도
  항목 제목 서식도 적용되지 않는다 — 규칙이 애초에 말을 거는 대상이 아니다. 판정은 인용 블록이
  "없음"이라고 선언하는지로 하며, 목록을 손으로 적지 않는다.

CI 연결은 `.github/workflows/ci.yml`과 `.pre-commit-config.yaml`에 있다.
"""

from __future__ import annotations

import datetime
import re
from pathlib import Path

# 현재 상태 문서가 시작해야 하는 두 줄.
_VERSION_LINE = re.compile(r"^> 버전: \d+\.\d+ · 최종 갱신: \d{4}-\d{2}-\d{2}\s*$")
_SCOPE_LINE = re.compile(r"^> 역할/범위:")

#: 제목 줄. 제목이 두 번 붙은 자리를 찾는 데 쓴다.
_HEADING = re.compile(r"^(#{1,6} )(.+)$")

# 이력 로그가 시작해야 하는 인용 블록.
_CORRESPONDING_LINE = re.compile(r"^> 대응 문서:")
# 대응 문서가 없다고 선언한 로그 — 작업 서사 로그다.
_NO_CORRESPONDING = re.compile(r"^> 대응 문서: 없음")

# 항목 제목: 날짜(또는 날짜 범위) + 구분자 + 제목. 버전 표기는 로그의 대응 관계에 따라 달라서
# 여기서 강제하지 않는다(`docs/README.md`의 표 참고) — 제목이 비어 있지 않은 것만 본다.
#
# 날짜 범위를 허용하는 이유: 여러 날에 걸친 작업을 하루로 줄여 적으면 언제부터 한 일인지가
# 사라진다. 정렬은 **시작 날짜**로 본다.
_ENTRY_HEADING = re.compile(r"^## (\d{4}-\d{2}-\d{2})(?: ~ \d{4}-\d{2}-\d{2})? — \S")
_DATE_HEADING = re.compile(r"^## (\d{4}-\d{2}-\d{2})")

# 손으로 고치지 않는 문서 — 헤더 규격의 대상이 아니다.
GENERATED_DOCS: frozenset[str] = frozenset(
    {"docs/api-reference.md", "docs/evaluation-reference.md", "sdk/README.md"}
)

# 자기 자신을 설명하느라 서식 예시를 본문에 담는 문서 — 예시가 위반으로 잡히면 안 된다.
FORMAT_SPEC_DOCS: frozenset[str] = frozenset({"docs/README.md"})


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def check_state_document(path: Path, display: str) -> list[str]:
    """현재 상태 문서가 버전·갱신일과 역할/범위 두 줄로 시작하는지."""
    if display in GENERATED_DOCS:
        return []
    lines = _lines(path)
    head = lines[:6]
    violations = []
    if not any(_VERSION_LINE.match(line) for line in head):
        violations.append(
            f"{display}: 앞부분에 `> 버전: X.Y · 최종 갱신: YYYY-MM-DD` 줄이 없다 — "
            "현재 상태 문서의 서식은 docs/README.md가 소유한다"
        )
    if not any(_SCOPE_LINE.match(line) for line in head):
        violations.append(f"{display}: 앞부분에 `> 역할/범위:` 줄이 없다")
    return violations


def check_log(path: Path, display: str) -> list[str]:
    """이력 로그의 인용 블록·항목 제목 서식·날짜 역순."""
    lines = _lines(path)
    violations = []

    corresponding = [line for line in lines[:10] if _CORRESPONDING_LINE.match(line)]
    if not corresponding:
        violations.append(
            f"{display}: 앞부분에 `> 대응 문서:` 인용 블록이 없다 — "
            "대응 문서가 없는 로그도 `> 대응 문서: 없음 — <무엇을 모으는 로그인지>`로 적는다"
        )
        return violations

    # 작업 서사 로그는 날짜가 아니라 주제로 절을 나눈다 — 아래 규칙의 대상이 아니다.
    if _NO_CORRESPONDING.match(corresponding[0]):
        return violations

    dates: list[datetime.date] = []
    for number, line in enumerate(lines, start=1):
        if not line.startswith("## "):
            continue
        entry = _ENTRY_HEADING.match(line)
        if entry is None:
            violations.append(
                f"{display}:{number}: 항목 제목이 `## <날짜> — <제목>` 형식이 아니다 — "
                "항목을 묶는 소제목이라면 `###`를 쓴다"
            )
            continue
        dates.append(datetime.date.fromisoformat(entry.group(1)))

    if dates != sorted(dates, reverse=True):
        violations.append(f"{display}: 항목이 날짜 역순이 아니다 — 최신 항목을 맨 위에 둔다")
    return violations


def state_documents(repo_root: Path, tracked: list[str]) -> list[str]:
    """현재 상태 문서의 경로 목록 — 목록을 손으로 적지 않고 커밋된 내용에서 고른다."""
    return sorted(
        path
        for path in tracked
        if path.endswith(".md")
        and not path.startswith("logs/")
        and (
            path.startswith("docs/")
            or path in ("README.md", "AGENTS.md", "cron/README.md")
            or re.fullmatch(r"src/\w+/AGENTS\.md", path)
        )
    )


def log_documents(tracked: list[str]) -> list[str]:
    return sorted(path for path in tracked if path.startswith("logs/") and path.endswith(".md"))


def doubled_headings(path: Path, display: str) -> list[str]:
    """제목이 **한 줄에 두 번** 붙은 자리.

    문서를 고치는 편집이 앵커를 두 번 맞혀 만드는 사고다. 실제로 그렇게 세 문서가 깨진 채
    커밋돼 이틀을 살았다 — 서식 검사가 머리말과 날짜 순서만 보고 **본문의 제목 줄은 보지
    않았기 때문이다.** 사람이 읽으면 바로 보이는데 아무것도 실패하지 않았다.
    """
    found: list[str] = []
    for number, line in enumerate(_lines(path), start=1):
        match = _HEADING.match(line)
        if not match:
            continue
        marker, body = match.group(1), match.group(2)
        half, odd = divmod(len(body), 2)
        # 두 가지 꼴을 본다: 글자가 통째로 두 번(`## 가가`)과 표식까지 두 번(`## 가## 가`).
        twice = not odd and half > 0 and body[:half] == body[half:]
        head, _, tail = body.partition(marker.strip() + " ")
        with_marker = bool(head) and head == tail
        if twice or with_marker:
            found.append(
                display
                + ":"
                + str(number)
                + ": 제목이 한 줄에 두 번 붙어 있다 — `"
                + line[:48]
                + "`"
            )
    return found


def check_repo(repo_root: Path, tracked: list[str]) -> list[str]:
    """커밋된 문서 전체를 검사해 위반 메시지 목록을 반환한다."""
    violations: list[str] = []
    for display in state_documents(repo_root, tracked):
        if display in FORMAT_SPEC_DOCS:
            # 서식을 설명하는 문서라 본문에 예시를 담는다. 헤더 자체는 검사하되 본문은 보지 않는다.
            violations.extend(check_state_document(repo_root / display, display))
            continue
        violations.extend(check_state_document(repo_root / display, display))
        violations.extend(doubled_headings(repo_root / display, display))
    for display in log_documents(tracked):
        violations.extend(check_log(repo_root / display, display))
        # 로그에도 같은 사고가 난다 — 이력을 덧붙이는 편집이 같은 앵커를 쓴다.
        violations.extend(doubled_headings(repo_root / display, display))
    return sorted(set(violations))


def has_date_heading(path: Path) -> bool:
    """날짜 제목이 하나라도 있는지 — 테스트가 로그 종류를 확인할 때 쓴다."""
    return any(_DATE_HEADING.match(line) for line in _lines(path))
