"""
레이어 간 import 방향이 뒤집히지 않았는지 `ast`로 검사한다.

역할/범위: `docs/layer-responsibilities.md`·`docs/architecture.md`가 정한 의존 방향
(`routers → services → core/ports(추상) → infra(구현)`)을 정적으로 강제한다. 규칙의 단일 출처는
아래 `LAYER_RULES`다 — 각 레이어 디렉터리마다 **import하면 안 되는** 모듈 접두사와 그 이유를
튜플 하나로 정의한다(같은 목록을 docstring에 한 번 더 적지 않는다 — 두 벌이 되면 어긋난다).

검사 대상 레이어는 `src/api/routers`, `src/api/services`, `src/api/presenters`,
`src/api/schemas`, `src/core`, `src/infra`, `src/collectors`, `src/shared` 여덟 곳이다. 한 파일은
자기를 가장 구체적으로 덮는 규칙 하나에만 걸린다(예: `src/api/routers/`의 파일은 `src/api/`를
덮는 다른 규칙이 생기더라도 자기 규칙으로만 판정한다).

`src/api/deps.py`처럼 배선(wiring)을 담당하는 파일은 정의상 구체 구현을 알아야 하므로 어느
레이어에도 속하지 않는다(`LAYER_RULES`의 디렉터리 밖이라 검사 대상이 아니다). 배치 경로의
배선을 담당하는 `scripts/`도 같은 이유로 규칙이 없다.

CI(`.github/workflows/ci.yml`)와 pre-commit 훅이 매번 이 검사를 돌린다 — `docs/ci-cd.md` 참고.
"""

from __future__ import annotations

import ast
from pathlib import Path

# (레이어 디렉터리, 금지 import 접두사, 이유) — 레이어 import 규칙의 단일 출처.
LAYER_RULES: tuple[tuple[str, tuple[str, ...], str], ...] = (
    (
        "src/api/routers",
        ("pymongo", "bson", "src.infra"),
        "라우터는 HTTP 계약만 다룬다 — 저장소 구현을 알면 안 된다",
    ),
    (
        "src/api/services",
        ("pymongo", "bson", "fastapi", "src.api.routers"),
        "서비스는 src/core/ports/의 추상 인터페이스에만 의존한다",
    ),
    (
        "src/api/presenters",
        ("fastapi", "pymongo", "bson", "src.api.routers", "src.api.services", "src.infra"),
        "presenter는 문서(dict)를 응답 스키마로 바꾸는 순수 함수다 — 전달 방식도 조회도 모른다",
    ),
    (
        "src/api/schemas",
        ("pymongo", "bson", "src.infra", "src.api.routers", "src.api.services"),
        "요청/응답 모델은 DB 저장 형식과 별개로 정의한다",
    ),
    (
        "src/core",
        ("fastapi", "pymongo", "bson", "src.api", "src.infra"),
        "도메인 계층은 전달 방식(HTTP)과 저장 기술을 모른다",
    ),
    (
        "src/infra",
        ("fastapi", "src.api"),
        "구현체는 자기를 쓰는 상위 레이어를 역참조하지 않는다",
    ),
    (
        "src/collectors",
        ("fastapi", "pymongo", "bson", "src.api", "src.infra"),
        "수집기는 순수 수집·파싱만 하고 저장은 호출자가 한다",
    ),
    (
        "src/shared",
        ("fastapi", "pymongo", "bson", "src.api", "src.core", "src.infra", "src.collectors"),
        "shared는 전 계층이 함께 쓰는 바닥이라 다른 계층을 하나도 모른다",
    ),
)


def _imported_modules(tree: ast.AST) -> list[tuple[str, int]]:
    """파일이 import하는 모듈 경로를 `(점 표기 모듈명, 줄번호)`로 모은다."""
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


def check_repo(repo_root: Path) -> list[str]:
    """`LAYER_RULES` 전체를 저장소에 적용해 위반 메시지 목록을 반환한다."""
    violations: list[str] = []
    for layer, forbidden, reason in LAYER_RULES:
        layer_dir = repo_root / layer
        if not layer_dir.exists():
            continue
        for path in sorted(layer_dir.rglob("*.py")):
            # 하위 레이어가 상위 규칙에 중복으로 걸리지 않도록, 더 구체적인 규칙이 있는
            # 디렉터리는 그 규칙에서만 검사한다(예: src/api/routers는 src/api 규칙 대상이 아니다).
            relative = path.relative_to(repo_root).as_posix()
            owner = max(
                (other for other, _, _ in LAYER_RULES if relative.startswith(other + "/")),
                key=len,
                default=layer,
            )
            if owner != layer:
                continue
            violations.extend(check_file(path, forbidden, reason))
    return violations
