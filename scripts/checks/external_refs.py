"""
저장소 바깥 자료를 가리키는 참조가 남아 있는지 텍스트 검사한다.

역할/범위: 이 저장소는 자기완결적이어야 한다 — 저장소만 clone한 사람이 코드와 문서만 보고
이해할 수 있어야 한다. 그래서 코드 주석·docstring·문서·워크플로 어디에도 저장소 밖 자료를
가리키는 표현을 남기지 않는다. 검사하는 패턴은 `PATTERNS`가 단일 출처다(요구사항 관리 티켓 코드,
저장소 밖 스프레드시트 문서, 회차 번호가 붙은 인터뷰 참조).

`ast`가 아니라 정규식으로 검사하는 이유: 대상이 코드 구조가 아니라 주석·문서 텍스트이고,
`.md`/`.yml`처럼 파이썬이 아닌 파일도 함께 봐야 하기 때문이다.

이 검사기 자신과 그 테스트·픽스처는 검출 패턴을 문자열로 담고 있어야 하므로 `SELF_EXEMPT`로
제외한다. 현재 저장소에는 위반이 다수 남아 있어 CI에 연결하지 않았다 — 켜는 방법은
`docs/ci-cd.md` 참고.
"""

from __future__ import annotations

import re
from pathlib import Path

# (컴파일된 패턴, 사람이 읽을 설명) — 검사 대상 패턴의 단일 출처.
PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"REQ-[A-Z]+-[0-9]+"), "요구사항 관리 티켓 코드"),
    (re.compile("요구사항" + "정의서"), "저장소 밖 요구사항 문서"),
    (re.compile(r"\.xlsx\b"), "저장소 밖 스프레드시트 파일"),
    (re.compile("PM 인터뷰|인터뷰 #"), "회차 번호가 붙은 인터뷰 참조"),
)

# 기본 검사 대상 디렉터리.
DEFAULT_ROOTS: tuple[str, ...] = ("src", "scripts", "tests", "docs", ".github")

# 검사 대상 확장자(바이너리·수집 픽스처 원문은 보지 않는다).
TEXT_SUFFIXES: frozenset[str] = frozenset({".py", ".md", ".yml", ".yaml", ".toml", ".sh"})

# 검출 패턴 자체를 담고 있어야 하는 파일들 — 검사에서 제외한다.
SELF_EXEMPT: frozenset[str] = frozenset(
    {
        "scripts/checks/external_refs.py",
        "scripts/check_external_refs.py",
        "tests/unit/test_external_refs.py",
        "tests/fixtures/bad_external_refs.md",
    }
)


def check_file(path: Path, display: str | None = None) -> list[str]:
    """파일 하나에서 저장소 밖 참조를 찾아 위반 메시지 목록을 반환한다."""
    label = display or str(path)
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return []

    violations = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for pattern, description in PATTERNS:
            match = pattern.search(line)
            if match is not None:
                violations.append(
                    f"{label}:{lineno}: 저장소 밖 참조 `{match.group(0)}`({description}) — "
                    f"저장소 안의 사실만으로 다시 쓸 것"
                )
    return violations


def check_repo(repo_root: Path, roots: tuple[str, ...] = DEFAULT_ROOTS) -> list[str]:
    """`roots` 아래의 텍스트 파일 전체를 검사해 위반 메시지 목록을 반환한다."""
    violations: list[str] = []
    for root in roots:
        base = repo_root / root
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix not in TEXT_SUFFIXES:
                continue
            relative = path.relative_to(repo_root).as_posix()
            if relative in SELF_EXEMPT or "__pycache__" in relative:
                continue
            violations.extend(check_file(path, display=relative))
    return violations
