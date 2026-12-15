r"""
문서·주석이 인용한 **저장소 안 경로**가 실제로 존재하는지 검사한다.

역할/범위: `external_refs.py`가 "저장소 밖을 가리키는 참조"를 막는다면, 이 검사기는 그 반대쪽
실패를 막는다 — 저장소 안을 가리키는 것처럼 보이지만 실은 그 파일이 없는 인용이다. 구조를
재배치하면 코드는 import 에러로 즉시 드러나지만 문서·주석의 경로 문자열은 조용히 낡아, 문서를
따라간 사람이 존재하지 않는 파일을 찾게 된다. 검출 대상은 세 가지다.

- 최상위 폴더명으로 시작하는 경로 표기(예: `src/core/services/collection/crawl_runner.py`) —
  인정하는 최상위 폴더 이름은 손으로 적지 않고 `top_level_dirs()`가 저장소에서 직접 읽는다
- 마크다운 상대 링크(예: `[제목](./collector-integration.md)`) — 링크가 있는 파일 기준으로
  해석한다. **마크다운 파일 안에서만** 그렇게 본다: 코드 파일 안의 같은 표기는 보통 내보낼
  글이고, 그 글이 어디에 쓰일지는 여기서 알 수 없다
- 최상위 폴더를 **뗀** 경로 표기(예: `core/services/x.py`, `errors/base.py`) — 앞을 생략해도
  저장소 안의 파일을 가리키는 인용이므로 낡으면 똑같이 사람을 헤매게 한다. 여기서는 루트 기준
  표기와 달리 "끝이 같은 파일이 저장소에 있는가"로 판정한다(`_matches_tracked_tail()`).
  저장소에 없는 폴더 이름으로 시작하는 표기(`res/results_2026-01-01.json` 같은 로컬 산출물,
  `dist/...` 같은 빌드 결과)는 저장소의 내용이 아니므로 판정 대상이 아니다
  (`tracked_dir_names()`). 그 **빌드 결과가 커밋된 폴더 아래**에 있을 때도 같다 — 같은 이유가
  성립하는데 시작하는 이름이 커밋돼 있다는 것만으로 판정 대상이 되면, 빌드 결과를 가리키는
  코드가 전부 위반이 된다(`_is_build_output()`). 판정 기준은 git이 그 경로를 무시하는가다.

**검사 대상에서 빼는 것과 그 이유**:

- `logs/`: 변경 이력 문서라 "그때는 있었지만 지금은 없는" 경로를 인용하는 것이 정상이다.
- 정규식 안의 경로: pre-commit `files:`나 워크플로의 `grep -E` 패턴은 `\.`처럼 이스케이프가 섞여
  경로 문자열로 성립하지 않는다 — 같은 줄에 `\.`가 있으면 그 줄은 보지 않는다.
- 자리표시자(`<source>`, `{job_id}`, `YYYY-MM-DD`, 비ASCII 예시명): 실제 경로가 아니라 형식을
  보여주는 표기다.
- `KNOWN_ABSENT`: "이 경로는 없다"는 사실 자체를 서술하려고 경로를 적는 자리와, 신규 도메인
  추가 절차가 보여주는 가상의 예시 파일 묶음. 목록의 각 항목은 이유를 함께 적고,
  `tests/unit/test_repo_paths.py`가 "정말로 아직 없는지"를 검증해 목록이 낡는 것을 막는다.

`sdk/`는 검사 대상이다. TypeScript SDK는 별도 하위 프로젝트라 그것을 설명하는 글이 경로를 `sdk/`
기준으로 적는데(예: `src/client.ts` = `sdk/src/client.ts`), 그것은 판정에서 흡수한다 — 루트에서
못 찾은 경로는 `SUBPROJECT_ROOTS` 아래에서 한 번 더 찾아본 뒤에 판정한다.

루트 설정 파일(`Dockerfile`, `pyproject.toml`, `.env.example`, `.gitignore`, `.dockerignore` 등)도
대상이다 — 특히 `pyproject.toml`의 per-file-ignore와 `.gitignore`/`.dockerignore`의 무시 규칙은 실제
저장소 경로를 적으므로, 그 경로가 옮겨지면 ignore가 조용히 꺼지는데 이 검사만이 그것을 드러낸다.
순회 규칙(확장자 없는 루트 파일 처리, 커밋되지 않는 경로 제외)은 `scripts/checks/scope.py`가
소유한다.

CI 연결은 `.github/workflows/ci.yml`과 `.pre-commit-config.yaml`에 있다 — 검사 목록 전체는
`docs/ci-cd.md` 참고.
"""

from __future__ import annotations

import os
import re
import subprocess
from functools import cache
from pathlib import Path

from scripts.checks.scope import iter_files


@cache
def top_level_dirs(repo_root: Path) -> tuple[str, ...]:
    """경로 표기의 시작으로 인정하는 최상위 폴더 이름 — 저장소에서 직접 읽는다.

    손으로 적은 목록은 폴더가 사라져도 남아 낡는다(없어진 이름이 계속 유효해 보이고, 새로 생긴
    폴더로 시작하는 잘못된 경로 표기는 아예 검사되지 않는다). 판정 기준은 "디스크에 무엇이
    있는가"가 아니라 "저장소에 무엇이 커밋돼 있는가"다 — clone한 사람이 보는 것이 그것이고,
    가상환경·캐시 같은 로컬 폴더는 저장소의 내용이 아니기 때문이다.
    """
    tracked = subprocess.run(
        ["git", "ls-files"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return tuple(sorted({line.split("/", 1)[0] for line in tracked.splitlines() if "/" in line}))


@cache
def tracked_files(repo_root: Path) -> tuple[str, ...]:
    """저장소에 커밋된 파일 경로 전부 — 최상위 폴더를 뗀 표기를 대조할 때 쓴다."""
    tracked = subprocess.run(
        ["git", "ls-files"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return tuple(line for line in tracked.splitlines() if line)


@cache
def tracked_dir_names(repo_root: Path) -> frozenset[str]:
    """저장소에 실재하는 폴더 이름 전부(깊이 무관) — 최상위 폴더를 뗀 표기의 판정 기준이다.

    `core/services/x.py`처럼 앞을 생략한 표기가 저장소 안 경로인지 아닌지는 첫 조각으로 가른다.
    `res/results_2026-01-01.json`(collector가 로컬에 남기는 디버그 산출물)이나 `dist/...`(빌드
    결과)처럼 저장소에 없는 폴더 이름으로 시작하면 저장소의 내용이 아니므로 판정 대상이 아니다.
    """
    return frozenset(part for path in tracked_files(repo_root) for part in path.split("/")[:-1])


@cache
def bare_path_pattern(repo_root: Path) -> re.Pattern[str]:
    """`src/...` 처럼 최상위 폴더명으로 시작하는 경로 표기를 찾는 정규식.

    **앞 글자를 본다.** 아래 `NON_ROOT_PATH`가 같은 이유로 이미 두고 있는 뒤돌아보기인데, 이쪽에
    빠져 있었다. 실제로 걸렸다: API가 여는 길(`prefix="/marketing/cards"`)은 URL이고 저장소에 그런
    폴더가 있을 이유가 없는데, 최상위 폴더 이름과 겹친다는 이유로 "실재하지 않는 경로"로 보고됐다.
    그 보고를 따르면 맞는 코드를 고치게 된다.

    다만 `/`를 **무조건** 막을 수는 없다. `../../sdk/src/x.ts` 같은 상대 인용도 `/` 뒤에 오고,
    그쪽은 진짜 저장소 경로다. 그래서 가르는 기준이 그 `/` **앞 글자**다 — 점이면 상대 경로이고
    (`../`, `./`), 점이 아니면 절대 경로이거나 주소다(`"/marketing`, `https://host/src`).
    """
    names = "|".join(re.escape(name) for name in top_level_dirs(repo_root))
    return re.compile(rf"(?<![\w.\\~-])(?<![^.]/)(?:{names})(?:/[A-Za-z0-9_.<>{{}}*-]+)+/?")


# 마크다운 상대 링크 `](./x.md)` / `](../x/y.md)` — 앵커(`#...`)는 떼고 본다.
RELATIVE_LINK = re.compile(r"\]\((\.{1,2}/[^)\s#]+)")

# "파일처럼 보이는데 최상위 폴더로 시작하지 않는 표기"(예: `core/services/x.py`, `errors/base.py`)를
# 찾는 정규식. 확장자를 요구해 오탐을 막는다 — 슬래시가 들어가는 일반 표기(`application/json` 같은
# 미디어 타입, `GET /activities` 같은 엔드포인트, `시작/마감` 같은 우리말 대비)에는 파일 확장자가
# 없다. 앞에 경로 문자가 붙은 경우(`https://…/a/b.json`, `~/app/docker-compose.yml`)는 저장소 밖
# 주소·경로라 뒤돌아보기로 걸러낸다.
PATH_SUFFIXES = "py|md|json|ya?ml|toml|ts|mjs|sh|txt|html|xml|css|cfg|ini|example"
NON_ROOT_PATH = re.compile(
    r"(?<![\w./\\~-])([A-Za-z_][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_.-]+)+\.(?:" + PATH_SUFFIXES + r"))"
    r"(?![A-Za-z0-9_/])"
)

# 실제 경로가 아니라 형식을 보여주는 자리표시자의 표식.
PLACEHOLDER_MARKERS: tuple[str, ...] = ("<", ">", "{", "}", "*", "YYYY", "MM-DD")

# 검사 대상 디렉터리·파일. `logs/`만 모듈 docstring의 이유로 뺀다.
DEFAULT_ROOTS: tuple[str, ...] = (
    "src",
    "scripts",
    "dags",
    "sdk",
    "tests",
    "docs",
    "cron",
    "deploy",
    "migrations",
    "pipelines",
    "marketing",
    "alembic.ini",
    ".github",
    "README.md",
    "AGENTS.md",
    "requirements.txt",
    "requirements-dev.txt",
    "requirements-airflow.txt",
    ".pre-commit-config.yaml",
    "docker-compose.yml",
    "docker-compose.rag.yml",
    "docker-compose.rag-gcp.yml",
    "Dockerfile",
    "pyproject.toml",
    ".env.example",
    ".gitignore",
    ".dockerignore",
)

TEXT_SUFFIXES: frozenset[str] = frozenset(
    {
        ".py",
        ".md",
        ".yml",
        ".yaml",
        ".toml",
        ".sh",
        ".txt",
        ".ts",
        ".mjs",
        ".json",
        ".conf",
        ".template",
        ".service",
        ".timer",
    }
)

# 루트에서 못 찾은 경로를 한 번 더 찾아보는 하위 프로젝트(모듈 docstring의 `sdk/` 설명 참고).
SUBPROJECT_ROOTS: tuple[str, ...] = ("sdk",)

# 일부러 "없는 경로"를 적는 자리 — 경로 → 그렇게 적는 이유.
KNOWN_ABSENT: dict[str, str] = {
    # sdk 코드젠 산출물 폴더 — git에 커밋하지 않는다(`sdk/.gitignore`, `docs/sdk.md` 참고).
    "src/generated/": "sdk 코드젠 산출물이라 git에 없다",
    "src/generated/schema.d.ts": "sdk 코드젠 산출물이라 git에 없다",
    "src/generated/endpoints/": "sdk 코드젠 산출물이라 git에 없다",
    "sdk/src/generated/": "sdk 코드젠 산출물이라 git에 없다(저장소 루트 기준 표기)",
    # 무시 규칙은 "커밋되지 않는 것"의 이름을 적는 것이 목적이라, 그 경로는 clone에 없는 것이 정상이다.
    ".claude/worktrees/": "커밋되지 않는 에이전트 로컬 산출물이라 clone에는 없다(.gitignore가 그 이름을 적는다)",
    # 문서가 "이 폴더는 두지 않는다"는 결정 자체를 서술하려고 이름을 적는다.
    "src/api/repositories/": "repository를 전부 src/infra/repositories/에 두기로 한 결정을 서술하는 이름",
    # 신규 API 도메인 추가 절차가 보여주는 가상의 `job` 도메인 예시 파일 묶음.
    "src/api/schemas/job.py": "신규 도메인 추가 절차의 가상 예시",
    "src/infra/repositories/job_repository.py": "신규 도메인 추가 절차의 가상 예시",
    "src/core/ports/job_repository.py": "신규 도메인 추가 절차의 가상 예시",
    "src/api/services/job_service.py": "신규 도메인 추가 절차의 가상 예시",
    "src/api/routers/jobs.py": "신규 도메인 추가 절차의 가상 예시",
    "src/api/presenters/job_presenter.py": "신규 도메인 추가 절차의 가상 예시",
    "src/api/responses/jobs.py": "신규 도메인 추가 절차의 가상 예시",
    "src/api/params/jobs.py": "신규 도메인 추가 절차의 가상 예시",
    "tests/unit/test_job_presenter.py": "신규 도메인 추가 절차의 가상 예시",
}

# 검출 대상 문자열 자체를 담아야 하는 파일 — 검사에서 제외한다.
SELF_EXEMPT: frozenset[str] = frozenset(
    {
        "scripts/checks/repo_paths.py",
        # 커밋되지 않는 경로의 이름을 문자열로 담아야 하는 파일.
        "scripts/checks/scope.py",
        "scripts/check_repo_paths.py",
        "tests/unit/test_repo_paths.py",
        "tests/fixtures/bad_repo_paths.md",
    }
)


@cache
def _ignored_by_git(repo_root: Path, cited: str) -> bool:
    """git이 이 경로를 무시하는가 — 즉 저장소의 내용이 아닌가."""
    completed = subprocess.run(
        ["git", "check-ignore", "-q", cited],
        cwd=repo_root,
        capture_output=True,
        check=False,
    )
    # 0은 무시 대상, 1은 아님, 그 밖은 판정 실패다. 판정 실패를 "무시 대상"으로 읽으면 검사가
    # 조용히 꺼지므로 그때는 무시 대상이 아니라고 본다.
    return completed.returncode == 0


@cache
def _names_in(folder: Path) -> frozenset[str]:
    """그 폴더가 **실제로 가진 이름들**. 한 번 읽고 기억한다."""
    try:
        return frozenset(entry.name for entry in folder.iterdir())
    except (FileNotFoundError, NotADirectoryError, PermissionError, OSError):
        return frozenset()


def _exists_as_written(base: Path, cited: str, *, anchor: Path) -> bool:
    """`Path.exists()`를 쓰지 않는 이유: 개발 기계의 파일 시스템은 대소문자를 가리지 않아
    `Src/Shared/Foo.py`에도 참을 준다. 그러면 **로컬 관문은 초록이고 CI만 빨갛다** — 실제로
    그렇게 갈려서, 글자만 다른 인용이 로컬 검사를 통과해 올라갔다.

    `..`를 먼저 접은 뒤, `anchor` 아래의 칸들을 **그 폴더가 가진 이름과 글자까지** 맞춘다.
    `anchor` 밖으로 나간 경로는 이 저장소가 답할 수 있는 것이 아니므로 있는 그대로 본다.
    """
    candidate = Path(os.path.normpath(base / cited))
    try:
        inside = candidate.relative_to(anchor)
    except ValueError:
        return candidate.exists()
    here = anchor
    for segment in inside.parts:
        if segment not in _names_in(here):
            return False
        here = here / segment
    return True


def _is_build_output(repo_root: Path, cited: str) -> bool:
    """빌드가 만드는 자리인가. 그 자리는 clone 직후에 없는 것이 정상이다."""
    return _ignored_by_git(repo_root, cited)


def _is_placeholder(candidate: str) -> bool:
    """자리표시자(형식 예시)인지 — 실제 경로로 볼 수 없는 표기인지 판단한다."""
    if any(marker in candidate for marker in PLACEHOLDER_MARKERS):
        return True
    # 저장소 안 경로는 전부 ASCII다 — 한글 등이 섞이면 `./파일명.md` 같은 설명용 표기다.
    return not candidate.isascii()


def _matches_tracked_tail(candidate: str, tracked: tuple[str, ...]) -> bool:
    """최상위 폴더를 뗀 표기(`errors/base.py`)가 실재하는 파일의 꼬리와 일치하는지 본다."""
    return any(path == candidate or path.endswith("/" + candidate) for path in tracked)


def _candidates(
    text: str, bare_path: re.Pattern[str], top_level: tuple[str, ...], dir_names: frozenset[str]
) -> list[tuple[int, str, str]]:
    """(줄 번호, 경로 문자열, 종류) 목록을 뽑는다. 종류는 `bare`/`link`/`non_root` 중 하나다."""
    found: list[tuple[int, str, str]] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if r"\." in line:  # 정규식 패턴 줄 — 경로 문자열로 성립하지 않는다
            continue
        # 외부 HTTP URL 안의 경로는 저장소 경로가 아니다. 같은 줄의 로컬 인용은 유지한다.
        line = re.sub(r"https?://[^\s<>\"\x27)]+", "", line)
        for match in bare_path.finditer(line):
            found.append((lineno, match.group(0), "bare"))
        for match in RELATIVE_LINK.finditer(line):
            found.append((lineno, match.group(1), "link"))
        for match in NON_ROOT_PATH.finditer(line):
            candidate = match.group(1)
            head = candidate.split("/", 1)[0]
            if head in top_level:
                continue  # 루트 기준 표기 — 위의 `bare`가 이미 실재 여부를 본다
            if head not in dir_names:
                continue  # 저장소에 없는 폴더 이름으로 시작 — 저장소 안 경로 표기가 아니다
            found.append((lineno, candidate, "non_root"))
    return found


def check_file(repo_root: Path, path: Path, display: str | None = None) -> list[str]:
    """파일 하나에서 실재하지 않는 저장소 안 경로 인용을 찾아 위반 메시지 목록을 반환한다."""
    label = display or str(path)
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return []

    violations = []
    top_level = top_level_dirs(repo_root)
    for lineno, raw, kind in _candidates(
        text, bare_path_pattern(repo_root), top_level, tracked_dir_names(repo_root)
    ):
        cited = raw.rstrip(".,)'\"`;:")
        if _is_placeholder(cited) or cited in KNOWN_ABSENT:
            continue
        if kind == "non_root":
            if _matches_tracked_tail(cited, tracked_files(repo_root)):
                continue
            violations.append(
                f"{label}:{lineno}: 저장소 안 경로 `{cited}`와 끝이 같은 파일이 저장소에 없다 — "
                f"현재 경로로 고치거나(최상위 폴더부터 쓰면 가장 분명하다) 인용을 지울 것"
            )
            continue
        if kind == "link":
            # 상대 링크의 뜻은 **그 링크가 살게 될 파일**이 정한다. 마크다운 파일 안이면 그
            # 파일의 이웃이지만, 코드 파일 안의 같은 표기는 보통 **내보낼 글**이고 그 글이
            # 어디에 쓰일지는 여기서 알 수 없다(문서 생성기가 그렇다). 그래서 마크다운에서만
            # 이웃으로 해석한다 — 코드 파일의 경로 인용은 아래 두 모양이 그대로 본다.
            if path.suffix.lower() != ".md":
                continue
            if _exists_as_written(path.parent, cited, anchor=repo_root):
                continue
        elif (
            _exists_as_written(repo_root, cited, anchor=repo_root)
            or any(
                _exists_as_written(repo_root / sub, cited, anchor=repo_root)
                for sub in SUBPROJECT_ROOTS
            )
            or _is_build_output(repo_root, cited)
        ):
            continue
        violations.append(
            f"{label}:{lineno}: 저장소 안 경로 `{cited}`가 실재하지 않는다 — "
            f"현재 경로로 고치거나 인용을 지울 것"
        )
    return violations


def check_repo(repo_root: Path, roots: tuple[str, ...] = DEFAULT_ROOTS) -> list[str]:
    """`roots` 아래의 텍스트 파일 전체를 검사해 위반 메시지 목록을 반환한다.

    `roots` 항목은 디렉터리와 개별 파일(예: 루트 `README.md`) 둘 다 될 수 있다 — 순회 규칙은
    `scripts/checks/scope.py`가 소유한다.
    """
    violations: list[str] = []
    for path, relative in iter_files(repo_root, roots, TEXT_SUFFIXES, SELF_EXEMPT):
        violations.extend(check_file(repo_root, path, display=relative))
    return violations
