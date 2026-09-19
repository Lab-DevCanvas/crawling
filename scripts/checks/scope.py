"""
텍스트 검사기들이 "저장소의 어떤 파일을 보는가"를 한 곳에서 정한다.

역할/범위: `external_refs.py`와 `repo_paths.py`는 보는 대상(`roots`)과 확장자는 다르지만, 파일을
훑는 방식은 같아야 한다 — 같은 순회 코드를 두 벌 두면 한쪽만 넓힐 때 다른 쪽에 구멍이 남는다.
그래서 순회 규칙은 이 모듈이 소유하고, 검사기는 자기 `roots`·확장자·제외 파일만 넘긴다.

순회 규칙은 두 가지다.

- `roots`에 **파일 이름을 직접 적으면 확장자와 무관하게 검사한다**(`Dockerfile`, `.env.example`
  처럼 확장자가 없거나 특이한 루트 파일이 조용히 빠지지 않게 한다). 디렉터리를 적으면 그 아래
  전체를 훑되 `suffixes`에 해당하는 파일만 본다.
- `UNCOMMITTED_PATHS` 아래는 보지 않는다. 검사가 보장하려는 것은 "clone한 사람이 보는 저장소"이고,
  코드젠·빌드 산출물과 내려받은 의존성은 clone에 들어 있지 않다. 유예가 아니라 적용 범위다 —
  이 경로들은 저장소의 내용이 아니므로 규칙이 말을 걸 대상 자체가 아니다.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

# 저장소에 커밋되지 않는 경로 — 코드젠 산출물·빌드 산출물·내려받은 의존성.
UNCOMMITTED_PATHS: tuple[str, ...] = (
    "__pycache__",
    "sdk/src/generated",
    "sdk/dist",
    "sdk/node_modules",
)


def _is_uncommitted(relative: str) -> bool:
    return any(
        relative == path or relative.startswith(path + "/") or f"/{path}/" in f"/{relative}"
        for path in UNCOMMITTED_PATHS
    )


def iter_files(
    repo_root: Path,
    roots: tuple[str, ...],
    suffixes: frozenset[str],
    exempt: frozenset[str] = frozenset(),
) -> Iterator[tuple[Path, str]]:
    """검사 대상 파일을 `(절대 경로, 저장소 기준 상대 경로)`로 내놓는다."""
    for root in roots:
        base = repo_root / root
        if not base.exists():
            continue
        if base.is_file():
            # 이름으로 직접 지목한 파일은 확장자를 따지지 않는다.
            candidates = [base]
            filter_by_suffix = False
        else:
            candidates = sorted(base.rglob("*"))
            filter_by_suffix = True
        for path in candidates:
            if not path.is_file():
                continue
            if filter_by_suffix and path.suffix not in suffixes:
                continue
            relative = path.relative_to(repo_root).as_posix()
            if relative in exempt or _is_uncommitted(relative):
                continue
            yield path, relative
