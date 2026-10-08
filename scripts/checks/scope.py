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
- `AGENT_LOCAL_PATHS` 아래도 보지 않는다. 이 검사들이 지키려는 것은 **이 저장소가 만드는 제품**,
  즉 코드(`src/`·`scripts/`·`sdk/`·`tests/`)와 그것을 설명하는 문서(`docs/`·`logs/`·루트 `README.md`·
  `AGENTS.md`·`cron/`)와 그 둘을 돌리는 설정(`.github/`·루트 설정 파일)이다. 여기 적힌 경로는 그중
  어느 것도 아니다 — 저장소를 여는 개발 도구가 자기 동작을 설정하는 파일이라, 도구를 바꾸면 통째로
  사라지고 제품의 동작에는 관여하지 않는다. 그래서 유예가 아니라 적용 범위 밖이다. 다만
  "목록에 없어서 안 걸린다"와 "대상이 아니라고 정했다"를 구분할 수 있게, 빠져 있는 것이 아니라
  여기서 명시적으로 걸러낸다.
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


# 저장소를 여는 개발 도구가 자기 동작을 설정하는 경로 — 이 저장소가 만드는 제품이 아니다.
AGENT_LOCAL_PATHS: tuple[str, ...] = (".claude",)


# 커밋되지만 **텍스트 검사의 대상이 아닌** 최상위 항목 — 이름 → 대상이 아닌 이유.
#
# 범위를 손으로 적은 목록으로만 두면 새 최상위 항목이 조용히 빠진다(실제로 관계형 저장소 관련
# 파일들이 그렇게 빠져 있었다). 그래서 `tests/unit/test_checker_scope.py`가 커밋된 최상위 항목을
# 직접 읽어 **`roots`에 있거나 여기 적혀 있거나** 둘 중 하나임을 요구한다. 여기 적는 행위가
# "대상이 아니라고 정했다"는 결정의 기록이고, 그래서 빠뜨림과 구분된다.
TEXT_CHECK_OUT_OF_SCOPE: dict[str, str] = {
    ".claude": "저장소를 여는 개발 도구의 자기 설정 — 이 저장소가 만드는 제품이 아니다",
    ".gitattributes": "줄바꿈 규칙만 적는 파일 — 경로도 문장도 인용하지 않는다",
    "openapi.json": "코드젠 산출물 — 손으로 고치지 않으며 드리프트 검사가 따로 지킨다",
}


def _matches(relative: str, paths: tuple[str, ...]) -> bool:
    return any(
        relative == path or relative.startswith(path + "/") or f"/{path}/" in f"/{relative}"
        for path in paths
    )


def out_of_scope(relative: str) -> bool:
    """검사 대상이 아닌 경로인지 — 커밋되지 않는 산출물이거나 에이전트 로컬 도구 설정이면 참."""
    return _matches(relative, UNCOMMITTED_PATHS) or _matches(relative, AGENT_LOCAL_PATHS)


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
            if relative in exempt or out_of_scope(relative):
                continue
            yield path, relative
