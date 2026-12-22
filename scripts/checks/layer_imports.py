"""
레이어 간 import 방향이 뒤집히지 않았는지 `ast`로 검사한다.

역할/범위: `docs/layer-responsibilities.md`·`docs/architecture.md`가 정한 의존 방향
(`routers → services → core/ports(추상) → infra(구현)`)을 정적으로 강제한다. 규칙의 단일 출처는
아래 `LAYER_RULES`다 — 각 대상(디렉터리 또는 파일 하나)마다 **import하면 안 되는** 모듈 접두사와
그 이유를 튜플 하나로 정의한다(같은 목록을 docstring에 한 번 더 적지 않는다 — 두 벌이 되면
어긋난다). 한 파일은 자기를 가장 구체적으로 덮는 규칙 하나에만 걸린다(예: `src/api/routers/`의
파일은 `src/api/`를 덮는 다른 규칙이 생기더라도 자기 규칙으로만 판정한다).

`src/` 아래의 모든 `.py`는 규칙이 있거나 `UNRULED_FILES`에 이유와 함께 등록돼 있어야 한다 —
둘 다 아닌 파일은 위반으로 보고한다. "규칙이 없는 것이 의도인지 누락인지 알 수 없는" 상태를
남기지 않기 위한 장치이고, 새 폴더를 만들면 규칙을 정하기 전까지 검사가 실패한다.

`UNRULED_FILES`는 유예 목록이 아니라 **규칙이 성립하지 않는 자리의 목록**이다: 조립 지점은 정의상
모든 레이어를 알아야 하므로 "무엇을 모르는가"로 규정할 대상 자체가 없다. 각 항목의 이유는 그
자리에 붙어 있고, `tests/unit/test_layer_imports.py`가 목록이 실재하는 파일만 담는지 검증한다.

`src/` 밖은 이 검사의 범위가 아니다 — `scripts/`는 배치 경로의 배선 지점이고, `tests/`는 레이어를
밖에서 호출해 동작을 고정하는 코드라 레이어에 속하지 않는다.

CI(`.github/workflows/ci.yml`)와 pre-commit 훅이 매번 이 검사를 돌린다 — `docs/ci-cd.md` 참고.
"""

from __future__ import annotations

import ast
from pathlib import Path

# 저장 기술 드라이버 — "이 계층은 저장 기술을 모른다"는 규칙이 가리키는 대상의 단일 출처.
# 새 저장소를 도입하면 그 드라이버 이름을 **여기에만** 더한다(규칙 항목마다 되풀이 적지 않는다).
# 관계형 저장소를 함께 쓰기로 했으므로(docs/schema-redesign-plan.md) 그 드라이버도 여기 있다 —
# 구조화 데이터를 관계형 저장소에 두더라도 도메인 계층이 그 사실을 알아서는 안 된다.
STORAGE_DRIVERS: tuple[str, ...] = ("redis", "pymongo", "bson", "sqlalchemy", "psycopg", "alembic")

# AI 공급자 SDK — "이 계층은 어느 AI를 쓰는지 모른다"는 규칙이 가리키는 대상의 단일 출처.
# 공급자를 더하면 그 SDK 이름을 **여기에만** 더한다.
#
# 저장 기술과 따로 둔 이유: 금지의 근거가 다르다. 저장 기술은 데이터를 어디에 두는지의 문제이고,
# AI 공급자는 **같은 일을 여러 공급자가 할 수 있다**는 문제다 — 도메인에 공급자가 박히면 공급자를
# 바꾸거나 여러 공급자를 엮는 구성(싼 분류로 먼저 걸러내고 남은 것만 비싼 모델로)을 넣을 때
# 도메인을 고쳐야 한다. 실제로 정제 모듈이 벤더 SDK를 직접 import하고 있었고, 그래서 어느 모델이
# 도는지 코드만 보고는 알 수 없었다.
#
# 구현은 `src/infra/`에만 두고 도메인은 `src/core/ports/`의 계약만 본다.
AI_PROVIDER_SDKS: tuple[str, ...] = ("anthropic", "openai", "google.generativeai", "google.auth")

# 파일 형식 라이브러리 — "이 계층은 엑셀을 어떻게 읽는지 모른다"는 규칙의 단일 출처.
#
# 저장 기술·AI 공급자와 따로 둔 이유: 금지의 근거가 또 다르다. 표를 파일로 바꾸는 일은 같은
# 일을 다른 것으로도 할 수 있고(다른 라이브러리, CSV, 외부 변환기), 그 선택이 도메인에 박히면
# 바꿀 때 도메인을 고쳐야 한다. 구현은 `src/infra/spreadsheet_openpyxl.py` 하나이고 도메인은
# `src/core/ports/spreadsheet.py`의 계약만 본다.
FILE_FORMAT_LIBRARIES: tuple[str, ...] = ("openpyxl", "xlsxwriter", "pandas")

# 관측 서비스 SDK — "이 계층은 오류와 이벤트가 어느 서비스로 가는지 모른다"는 규칙의 단일 출처.
#
# 앞의 셋과 따로 둔 이유: 이것은 **무엇이 바깥으로 나가는가**의 문제다. SDK를 여러 곳에서 부르면
# 본문을 지우는 일도 그 곳마다 해야 하고, 한 곳이 빠뜨리면 사용자의 글이 나간다. 부르는 곳은
# `src/infra/`뿐이다. `posthog`는 지금 쓰지 않지만(직접 보낸다) 도입하더라도 같은 규칙을 따르므로
# 미리 적는다.
TELEMETRY_SDKS: tuple[str, ...] = ("sentry_sdk", "posthog")

# (대상 경로, 금지 import 접두사, 이유) — 레이어 import 규칙의 단일 출처.
# 대상 경로는 디렉터리(그 아래 전체) 또는 파일 하나다.
LAYER_RULES: tuple[tuple[str, tuple[str, ...], str], ...] = (
    (
        "src/api/routers",
        (*STORAGE_DRIVERS, *TELEMETRY_SDKS, "src.infra"),
        "라우터는 HTTP 계약만 다룬다 — 저장소 구현을 알면 안 된다",
    ),
    (
        "src/api/streams",
        (*STORAGE_DRIVERS, *TELEMETRY_SDKS, *AI_PROVIDER_SDKS, "src.infra", "src.api.routers"),
        "스트림은 HTTP 전송 수명만 관리하며 검색 정책과 저장 구현을 갖지 않는다",
    ),
    (
        "src/api/services",
        (
            *STORAGE_DRIVERS,
            *TELEMETRY_SDKS,
            *FILE_FORMAT_LIBRARIES,
            "fastapi",
            "src.api.routers",
            "src.api.streams",
        ),
        "서비스는 src/core/ports/의 추상 인터페이스에만 의존한다",
    ),
    (
        "src/api/presenters",
        (
            *STORAGE_DRIVERS,
            *TELEMETRY_SDKS,
            "fastapi",
            "src.api.routers",
            "src.api.services",
            "src.infra",
            "src.api.streams",
        ),
        "presenter는 문서(dict)를 응답 스키마로 바꾸는 순수 함수다 — 전달 방식도 조회도 모른다",
    ),
    (
        "src/api/schemas",
        (*STORAGE_DRIVERS, *TELEMETRY_SDKS, "src.infra", "src.api.routers", "src.api.services"),
        "요청/응답 모델은 DB 저장 형식과 별개로 정의한다",
    ),
    (
        # `fastapi`는 금지하지 않는다 — 문서화 상수의 키가 `fastapi.status`의 상태코드 상수다.
        "src/api/responses",
        (
            *STORAGE_DRIVERS,
            *TELEMETRY_SDKS,
            "src.infra",
            "src.api.routers",
            "src.api.services",
            "src.api.presenters",
            "src.api.errors",
        ),
        "responses는 에러 응답 문서화 상수만 둔다 — 실제 예외 변환도 조회도 모른다",
    ),
    (
        # `fastapi`는 금지하지 않는다 — 별칭의 알맹이가 `fastapi.Query(...)`다.
        "src/api/params",
        (
            *STORAGE_DRIVERS,
            *TELEMETRY_SDKS,
            "src.infra",
            "src.api.routers",
            "src.api.services",
            "src.api.presenters",
            "src.api.responses",
        ),
        "params는 쿼리 파라미터 별칭만 정의한다 — 비즈니스 규칙도 응답 조립도 모른다",
    ),
    (
        "src/api/errors",
        (
            *STORAGE_DRIVERS,
            *TELEMETRY_SDKS,
            "src.infra",
            "src.api.routers",
            "src.api.services",
            "src.api.presenters",
            "src.api.params",
            "src.collectors",
        ),
        "에러 핸들러는 예외를 Problem Details 응답으로 바꾸기만 한다 — 조회도 비즈니스 규칙도 모른다",
    ),
    (
        "src/api/middleware",
        (
            *STORAGE_DRIVERS,
            *TELEMETRY_SDKS,
            "src.infra",
            "src.api",
            "src.core",
            "src.collectors",
        ),
        "미들웨어는 모든 요청이 지나가는 기반 설비다 — 특정 도메인도 DB 연결도 모른다",
    ),
    (
        # `src.api.deps`는 금지하지 않는다 — 인가 의존성은 주입받을 구현을 **조립 지점에서**
        # 받아야 하고, 그 지점이 `deps.py`다. `src.infra`를 직접 금지하는 것으로 "구현을 고르지
        # 않는다"는 규칙은 지켜진다: 고르는 일은 `deps.py`가 하고 여기는 받기만 한다.
        "src/api/auth",
        (
            *STORAGE_DRIVERS,
            *TELEMETRY_SDKS,
            "src.infra",
            "src.api.routers",
            "src.api.services",
            "src.api.presenters",
            "src.collectors",
        ),
        "인증·인가는 토큰을 꺼내 호출자를 판정하기만 한다 — 저장 기술도 구현 선택도 모른다",
    ),
    (
        "src/core",
        (
            *STORAGE_DRIVERS,
            *TELEMETRY_SDKS,
            *AI_PROVIDER_SDKS,
            *FILE_FORMAT_LIBRARIES,
            "fastapi",
            "src.api",
            "src.infra",
            "scripts",
        ),
        "도메인 계층은 전달 방식(HTTP)·저장 기술·어느 AI 공급자인지·어떤 파일 형식인지를 모른다",
    ),
    (
        # **이 파일만** `scripts/`를 부를 수 있다. 알림을 보내는 모양(상자와 평문, 길이 상한,
        # 심각도별 색)이 한 벌이어야 하는데, 그 한 벌은 오케스트레이터 환경에서도 불려야 해서
        # 표준 라이브러리만 쓰는 `scripts/orchestration/`에 산다. 두 벌로 만들면 한쪽만
        # 고쳐지고, 그 실패는 "어떤 알림은 색이 없다"로만 드러난다.
        #
        # 그래서 방향을 금지하지 않고 **자리를 좁힌다** — 다음 사람이 "전례가 있다"고 읽어
        # 아무 데서나 부르지 않게.
        "src/infra/alerting.py",
        # 저장 드라이버 금지를 **여기에도 적는다.** 파일 규칙이 폴더 규칙을 가리므로(가장
        # 구체적인 규칙 하나만 적용된다), 빠뜨리면 이 파일만 그 금지 밖으로 나간다.
        (*STORAGE_DRIVERS, *TELEMETRY_SDKS, "fastapi", "src.api"),
        "알림 보내기의 한 벌을 쓰는 유일한 자리 — 그 모양을 두 곳에서 관리하지 않는다",
    ),
    (
        "src/infra",
        ("fastapi", "src.api", "scripts"),
        "구현체는 자기를 쓰는 상위 레이어를 역참조하지 않는다(알림만 예외 — 위 항목)",
    ),
    (
        "src/collectors",
        (*STORAGE_DRIVERS, *TELEMETRY_SDKS, "fastapi", "src.api", "src.infra"),
        "수집기는 순수 수집·파싱만 하고 저장은 호출자가 한다",
    ),
    (
        "src/shared",
        (
            *STORAGE_DRIVERS,
            *TELEMETRY_SDKS,
            "fastapi",
            "src.api",
            "src.core",
            "src.infra",
            "src.collectors",
        ),
        "shared는 전 계층이 함께 쓰는 바닥이라 다른 계층을 하나도 모른다",
    ),
)

# 레이어 규칙이 성립하지 않는 파일 — 경로 → 그 이유.
UNRULED_FILES: dict[str, str] = {
    "src/api/main.py": (
        "앱 조립 지점 — 라우터·미들웨어·에러 핸들러·DB 인덱스를 모두 알아야 앱을 만들 수 있어서, "
        "'무엇을 모르는가'로 규정할 대상이 없다"
    ),
    "src/api/workbench.py": (
        "평가 작업대의 앱 조립 지점 — `main.py`와 같은 이유다. 운영 API와 다른 앱 객체·포트·"
        "컨테이너로 가르면서도 같은 묶음에 두는 까닭은, 새 최상위 묶음이 이 검사와 라우터·토큰 "
        "검사의 대상 목록에 없어 아무 제약도 받지 않고 태어나기 때문이다"
    ),
    "src/api/deps.py": (
        "의존성 배선 지점 — 주입할 구체 구현(src/infra/repositories/*)을 아는 유일한 자리라서, "
        "구현을 모른다는 규칙을 세울 수 없다"
    ),
    "src/__init__.py": "내용 없는 패키지 표지 파일 — import 자체가 없다",
    "src/api/__init__.py": "내용 없는 패키지 표지 파일 — import 자체가 없다",
}

# 규칙 유무를 따지는 범위. `scripts/`(배치 배선)와 `tests/`(레이어를 밖에서 호출)는 대상이 아니다.
RULED_ROOT = "src"


def _imported_modules(tree: ast.AST) -> list[tuple[str, int]]:
    """파일이 import하는 모듈 경로를 `(점 표기 모듈명, 줄번호)`로 모은다.

    상대 import(`from . import x`)는 여기서 모듈 경로를 확정할 수 없어 빠지지만, 그 대신 저장소
    전체에서 상대 import 자체를 금지하고 ruff `TID252`가 강제한다(`pyproject.toml` 참고).
    """
    modules: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend((alias.name, node.lineno) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.append((node.module, node.lineno))
    return modules


def _violates(module: str, forbidden: str) -> bool:
    return module == forbidden or module.startswith(forbidden + ".")


def check_file(path: Path, forbidden: tuple[str, ...], reason: str) -> list[str]:
    """파일 하나가 `forbidden` 접두사의 모듈을 import하는지 검사한다."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError as exc:
        return [f"{path}: 파싱 실패({exc})"]

    violations = []
    for module, lineno in _imported_modules(tree):
        for prefix in forbidden:
            if _violates(module, prefix):
                violations.append(f"{path}:{lineno}: `{module}` import 금지 — {reason}")
                break
    return violations


def _owner(relative: str) -> str | None:
    """경로를 가장 구체적으로 덮는 규칙 대상 이름 — 덮는 규칙이 없으면 None."""
    owners = [
        target
        for target, _, _ in LAYER_RULES
        if relative == target or relative.startswith(target + "/")
    ]
    return max(owners, key=len) if owners else None


def unruled_files(repo_root: Path) -> list[str]:
    """`src/` 아래에서 규칙도 없고 `UNRULED_FILES`에도 없는 파일의 위반 메시지."""
    violations: list[str] = []
    root = repo_root / RULED_ROOT
    if not root.exists():
        return violations
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(repo_root).as_posix()
        if "__pycache__" in relative:
            continue
        if _owner(relative) is not None or relative in UNRULED_FILES:
            continue
        violations.append(
            f"{relative}: 레이어 import 규칙이 없다 — scripts/checks/layer_imports.py의 "
            f"LAYER_RULES에 규칙을 추가하거나, 규칙이 성립하지 않는 자리라면 UNRULED_FILES에 "
            f"이유와 함께 등록할 것"
        )
    return violations


def check_repo(repo_root: Path) -> list[str]:
    """`LAYER_RULES` 전체를 저장소에 적용해 위반 메시지 목록을 반환한다.

    규칙 위반과 함께, 규칙이 배정되지 않은 `src/` 아래 파일도 위반으로 보고한다.
    """
    violations: list[str] = []
    for target, forbidden, reason in LAYER_RULES:
        base = repo_root / target
        if not base.exists():
            continue
        paths = [base] if base.is_file() else sorted(base.rglob("*.py"))
        for path in paths:
            relative = path.relative_to(repo_root).as_posix()
            if "__pycache__" in relative:
                continue
            # 하위 레이어가 상위 규칙에 중복으로 걸리지 않도록, 더 구체적인 규칙이 있는
            # 자리는 그 규칙에서만 검사한다(예: src/api/routers는 src/api 규칙 대상이 아니다).
            if _owner(relative) != target:
                continue
            violations.extend(check_file(path, forbidden, reason))
    violations.extend(unruled_files(repo_root))
    return violations
