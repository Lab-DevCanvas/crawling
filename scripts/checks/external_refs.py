"""
저장소 바깥 자료를 가리키는 참조가 남아 있는지 텍스트 검사한다.

역할/범위: 이 저장소는 자기완결적이어야 한다 — 저장소만 clone한 사람이 코드와 문서만 보고
이해할 수 있어야 한다. 그래서 코드 주석·docstring·문서·워크플로 어디에도 저장소 밖 자료를
가리키는 표현을 남기지 않는다. 검사하는 패턴은 `PATTERNS`가 단일 출처다(요구사항 관리 티켓 코드,
저장소 밖 스프레드시트 문서, 회차 번호가 붙은 인터뷰 참조, 저장소 밖 결정권자 인용, 저장소 밖
설계 산출물(seed) 참조, 다른 저장소·프로젝트 이름, 외부 협업 도구 페이지, clone하면 성립하지
않는 상위 경로 표기, 저장소 밖 작업 프로세스 용어).

검사 범위는 "저장소에 커밋되는 텍스트 전부"다(`DEFAULT_ROOTS`·`TEXT_SUFFIXES`, 순회 규칙은
`scripts/checks/scope.py`). `logs/`도 예외가 아니다 — 과거 기록이라도 저장소 밖 이름을 남기면
clone한 사람이 확인할 수 없다. 그래서 기록해야 할 사실은 남기고, 그것을 가리키던 저장소 밖 용어만
저장소 안의 말로 바꿔 쓴다. TypeScript SDK(`sdk/`)와 루트 설정 파일(`Dockerfile`,
`pyproject.toml`, `.env.example`, `.gitignore`, `.dockerignore` 등)도 같은 이유로 대상이다.

`ast`가 아니라 정규식으로 검사하는 이유: 대상이 코드 구조가 아니라 주석·문서 텍스트이고,
`.md`/`.yml`처럼 파이썬이 아닌 파일도 함께 봐야 하기 때문이다.

이 검사기 자신과 그 테스트·픽스처는 검출 패턴을 문자열로 담고 있어야 하므로 `SELF_EXEMPT`로
제외한다. CI 연결은 `.github/workflows/ci.yml`과 `.pre-commit-config.yaml`에 있다 —
검사 목록 전체는 `docs/ci-cd.md` 참고.
"""

from __future__ import annotations

import re
from pathlib import Path

from scripts.checks.scope import iter_files

# 다른 저장소/프로젝트 이름 — 이 저장소만 clone한 사람은 존재 자체를 알 수 없다.
_FOREIGN_PROJECTS = "GraphNode|z_npm_sdk|sibling 프로젝트"

# (컴파일된 패턴, 사람이 읽을 설명) — 검사 대상 패턴의 단일 출처.
PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"REQ-[A-Z]+-[0-9]+"), "요구사항 관리 티켓 코드"),
    (re.compile("요구사항" + "정의서"), "저장소 밖 요구사항 문서"),
    # `.xlsx`를 **형식 이름으로** 쓰는 것은 막지 않는다(2026-11-25에 좁혔다).
    #
    # 이 패턴이 막으려던 것은 저장소 밖에 있는 **그 문서** — 조직 드라이브에만 있는
    # 요구사항 정의서 — 를 가리키는 일이다. 확장자 자체를 막으면 골든셋을 엑셀로 내려받는
    # 경로의 파일 이름과 미디어 유형까지 걸리는데, 그 값들은 **저장소 안의 사실**이고
    # 다시 쓸 방법이 없다.
    #
    # 그래서 **이름이 붙은** `.xlsx`만 잡고, 이 저장소가 만드는 파일 이름은 범위에서
    # 뺀다. 예외를 적는 것이 아니라 **패턴의 범위를 좁히는** 일이다 — 범위를 좁히는 것은
    # 규칙을 고치는 일이고, 이 저장소가 금지한 것은 규칙을 그대로 둔 채 예외를 적는 것이다.
    (
        re.compile(r"(?<![\w./-])(?!golden-set)[\w가-힣][\w가-힣_-]*\.xlsx"),
        "저장소 밖 스프레드시트 파일",
    ),
    # `회차`는 이 저장소의 도메인에서도 쓰이는 말이라(공고의 모집 회차 등) 인터뷰와 붙은 표기만 잡는다.
    (
        re.compile("PM 인터뷰|인터뷰 #|인터뷰 라운드|seed 인터뷰|회차 인터뷰|인터뷰 회차"),
        "회차 번호가 붙은 인터뷰 참조",
    ),
    (
        re.compile("PM 결정|PM 판단|PM 확인|PM 승인|PM 지시|PM이 결정|사용자 확정|사용자가 확정"),
        "저장소 밖 결정권자 인용",
    ),
    # 설계 산출물을 뜻하는 seed — 테스트 헬퍼 `_seed()`나 식별자 안의 seed는 앞 글자로 구분한다.
    (
        re.compile(r"(?<![\w_])seed\s*(가|의|는|를)|seed 원칙|seed 요구|seed 기준|seed 스펙"),
        "저장소 밖 설계 산출물 참조",
    ),
    (re.compile(_FOREIGN_PROJECTS), "다른 저장소·프로젝트 이름"),
    (re.compile("팀 노션|노션 문서|Notion 문서|Notion 페이지"), "외부 협업 도구 페이지"),
    # clone하면 저장소 루트가 곧 여기이므로 상위 경로 표기는 성립하지 않는다.
    (re.compile(r"Project[/\\]crawling"), "저장소 밖 상위 경로 표기"),
    # 저장소 밖 작업 프로세스의 용어 — 저장소 안에 그 절차의 정의가 없으므로 clone한 사람은
    # 무엇을 가리키는지 알 수 없다. 기록해야 할 사실(무엇을 왜 바꿨는가, 그것이 어떻게 드러났는가)은
    # 저장소 안의 말(회귀 테스트, 재검토, 어떤 작업, 무엇을 만족해야 했는지)로 쓴다.
    (re.compile("서브에이전트"), "저장소 밖 작업 수행 주체"),
    # `백그라운드`는 이 저장소의 정상 용법이라 앞 글자로 구분한다.
    (re.compile("(?<!백그)라운드"), "저장소 밖 작업 회차 표현"),
    (re.compile("검수"), "저장소 밖 작업 승인 절차"),
    (re.compile("완료조건"), "저장소 밖 작업 종료 기준"),
    # `10단계`·`20단계` 같은 정상 표기에 부분 일치하지 않게 앞 숫자를 배제한다.
    (re.compile("(?<![0-9])0단계"), "저장소 밖 로드맵 단계 번호"),
)

# 기본 검사 대상 디렉터리·파일 — 저장소에 커밋되는 텍스트 전부다. `logs/`도 예외가 아니다(과거
# 이력 문서라도 저장소 밖 이름을 남기면 clone한 사람이 확인할 수 없다). `sdk/`도 예외가 아니다 —
# 같은 저장소에 커밋되는 하위 프로젝트라 clone한 사람이 그대로 읽는다.
DEFAULT_ROOTS: tuple[str, ...] = (
    "src",
    "scripts",
    "dags",
    "sdk",
    "tests",
    "docs",
    "logs",
    "cron",
    "deploy",
    "migrations",
    "pipelines",
    "marketing",
    "alembic.ini",
    ".github",
    "README.md",
    "AGENTS.md",
    "requirements-airflow.txt",
    "docker-compose.yml",
    "docker-compose.rag.yml",
    "docker-compose.rag-gcp.yml",
    "Dockerfile",
    "pyproject.toml",
    "requirements.txt",
    "requirements-dev.txt",
    ".env.example",
    ".pre-commit-config.yaml",
    ".gitignore",
    ".dockerignore",
)

# 검사 대상 확장자(바이너리·수집 픽스처 원문은 보지 않는다). TypeScript SDK의 `.ts`/`.mjs`와
# 그 설정 `.json`도 사람이 읽는 텍스트라 포함한다.
TEXT_SUFFIXES: frozenset[str] = frozenset(
    {
        ".py",
        ".md",
        ".yml",
        ".yaml",
        ".toml",
        ".sh",
        ".ts",
        ".mjs",
        ".json",
        ".conf",
        ".template",
        ".service",
        ".timer",
    }
)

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
    """`roots` 아래의 텍스트 파일 전체를 검사해 위반 메시지 목록을 반환한다.

    `roots` 항목은 디렉터리와 개별 파일(예: 루트 `README.md`) 둘 다 될 수 있다 — 순회 규칙은
    `scripts/checks/scope.py`가 소유한다.
    """
    violations: list[str] = []
    for path, relative in iter_files(repo_root, roots, TEXT_SUFFIXES, SELF_EXEMPT):
        violations.extend(check_file(path, display=relative))
    return violations
