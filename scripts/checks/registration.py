"""새로 더한 구조물이 **등록되어야 하는 자리에 등록됐는지** 검사한다.

역할/범위: 이 저장소에서 반복된 결함의 **공통 원인 하나**를 막는다 — 새 구조물을 더할 때 등록할
자리가 여러 곳이고, 그 등록을 **사람이 기억해야** 했다. 기억에 맡긴 결과가 이렇다:

| 더한 것 | 등록해야 하는 자리 | 실제로 빠뜨린 수 |
|---|---|---|
| 새 최상위 폴더 | 디렉터리 문서 | 셋 중 셋 |
| 새 런타임 선언 파일 | 배포 판정 경로 | 하나 중 하나 |
| 새 검사기 | CI · pre-commit · 진입 문서 | 여덟 |
| 새 DAG | 파싱 확인의 등록 목록 | 추적 수단 자체가 없었다 |
| 마케팅 선언의 분야 이름 | 분야 이름의 단일 출처 | 낡은 이름 하나와 빠진 분야 셋 |
| 새 진입점 스크립트 | 디렉터리 문서의 트리 | 일곱 |

빠뜨려도 **아무것도 실패하지 않는다.** 그래서 사람이 물어볼 때까지 남아 있었고, 그 질문이 매번
반복됐다. 이 검사기는 그 질문을 관문으로 바꾼다.

## 왜 검사기 하나에 모으는가

규칙마다 검사기를 만들면 **검사기를 등록하는 일 자체가 또 빠진다**(실제로 여덟 번 빠졌다).
부류가 늘어도 이 파일 한 곳에 규칙을 더하면 CI·pre-commit 배선은 그대로다.

## 예외는 이유와 함께 적는다

"지금은 등록하지 않는 것이 맞다"가 있을 수 있다. 그럴 때 이름만 빼지 않고 **왜인지**를 적는다 —
이유 없는 예외는 영구히 남고, 그러면 그 자리는 다시 검사 밖이 된다.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.shared.config.evaluation_metrics import MetricDeclaration

import ast
import re
import subprocess
from pathlib import Path

#: 등록을 확인하는 자리들.
STRUCTURE_DOC = Path("docs") / "directory-structure.md"
WORKFLOW = Path(".github") / "workflows" / "ci.yml"
PRE_COMMIT = Path(".pre-commit-config.yaml")
ENTRY_DOC = Path("AGENTS.md")
DEPLOY_DECISION = Path("scripts") / "should_deploy.sh"
DAG_PARSING_TEST = Path("tests") / "dags" / "test_dag_parsing.py"
DAGS_DIR = Path("dags")
IGNORE_FILE = Path(".dockerignore")

#: 서버가 **도는 동안 읽는** 선언이 사는 폴더.
#:
#: 이 폴더의 파일이 바뀌면 배포가 일어나야 한다 — 빠지면 선언만 바꾼 커밋이 배포되지 않고
#: 서버가 옛 내용으로 계속 돈다. 실제로 그랬다.
RUNTIME_DIRS: tuple[str, ...] = ("pipelines", "marketing")

#: 디렉터리 문서에 적지 않는 최상위 폴더와 그 이유.
STRUCTURE_EXEMPT: dict[str, str] = {
    ".github": "워크플로 정의다. 검사 범위와 각 워크플로의 역할은 docs/ci-cd.md가 소유한다",
}

#: 관문으로 걸지 않는 검사기와 그 이유.
GATE_EXEMPT: dict[str, str] = {
    "check_env_readiness": (
        "관문이 아니라 **보고기**다 — 지금 어느 기능이 왜 꺼졌는지 사람이 읽는 용도이고, "
        "값을 빠뜨려 꺼진 기능이 있는 것은 전환 중의 정상 상태일 수 있다"
    ),
    "check_infisical_parity": (
        "비밀값 저장소 자격증명이 필요해 로컬에서 돌 수 없다 — CI에서만 돈다"
    ),
}


def _tracked_top_level_dirs(repo_root: Path) -> list[str]:
    """커밋된 최상위 디렉터리 이름."""
    listing = subprocess.run(  # noqa: S603 - 인자를 목록으로 넘긴다
        ["git", "-C", str(repo_root), "ls-files"],
        capture_output=True,
        check=True,
        encoding="utf-8",
        errors="replace",
    ).stdout
    found = {line.split("/", 1)[0] for line in listing.splitlines() if "/" in line}
    return sorted(found)


def _read(repo_root: Path, relative: Path) -> str:
    path = repo_root / relative
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def _tree_block(document: str) -> str:
    """디렉터리 문서의 **첫 울타리 블록** — 전체 트리가 사는 자리.

    블록을 찾지 못하면 빈 문자열을 돌려준다. 그러면 모든 폴더가 위반이 되어 검사가 조용히
    꺼지지 않는다 — 트리를 못 읽은 것과 트리에 다 적힌 것은 구별돼야 한다.
    """
    parts = document.split("```")
    return parts[1] if len(parts) > 2 else ""


def unregistered_directories(repo_root: Path) -> list[str]:
    """디렉터리 문서에 적히지 않은 최상위 폴더.

    그 문서는 **트리와 폴더별 책임의 단일 진실**을 자임한다. 거기 없는 폴더는 그 문서만 읽는
    사람(새로 오는 사람, 변경을 검토하는 사람)에게 **존재하지 않는다.**
    """
    document = _read(repo_root, STRUCTURE_DOC)
    if not document:
        return [f"{STRUCTURE_DOC.as_posix()}를 읽을 수 없다 — 이 검사가 공회전한다"]
    # **트리에서 찾는다.** 문서 어디에든 이름이 있으면 통과이던 동안, 책임표에만 적힌 폴더가
    # 트리에서 빠진 채 남았다(`marketing/`이 그랬다). 완전함을 자임하는 것은 트리고, 트리를
    # 읽는 사람은 거기 없는 폴더를 **없는 것으로 읽는다.**
    tree = _tree_block(document)
    missing = []
    for name in _tracked_top_level_dirs(repo_root):
        if name in STRUCTURE_EXEMPT or f"{name}/" in tree:
            continue
        missing.append(
            f"최상위 폴더 `{name}/`가 {STRUCTURE_DOC.as_posix()}에 없다 — "
            f"그 문서만 읽는 사람에게는 존재하지 않는 폴더다. 트리와 책임표에 더하거나, "
            f"적지 않는 이유를 {__name__.rsplit('.', 1)[-1]}의 STRUCTURE_EXEMPT에 등록할 것"
        )
    return missing


def unregistered_scripts(repo_root: Path) -> list[str]:
    """디렉터리 문서의 트리에 **적히지 않은 진입점 스크립트.**

    그 트리는 `scripts/`의 파일을 하나씩 적는다 — 어느 스크립트가 무엇을 하는지 거기서 찾기
    때문이다. 빠뜨려도 아무것도 실패하지 않고, 실제로 일곱이 빠져 있었다. 그중 둘은 골든셋을
    만들고 RAG 증거를 모으는 자리였다: 문서만 읽는 사람에게는 **그 일을 하는 수단이 없다.**
    """
    tree = _tree_block(_read(repo_root, STRUCTURE_DOC))
    if not tree:
        return [f"{STRUCTURE_DOC.as_posix()}의 트리를 읽을 수 없다 — 이 검사가 공회전한다"]
    folder = repo_root / "scripts"
    found = sorted(
        path.name
        for path in folder.glob("*")
        if path.is_file() and path.suffix in (".py", ".sh") and path.name != "__init__.py"
    )
    if not found:
        return ["`scripts/`에서 진입점을 하나도 찾지 못했다 — 폴더 이름이 바뀌면 이 검사가 꺼진다"]
    return [
        f"`scripts/{name}`이 {STRUCTURE_DOC.as_posix()}의 트리에 없다 — "
        f"그 문서에서 수단을 찾는 사람에게는 없는 스크립트다"
        for name in found
        if name not in tree
    ]


def unregistered_runtime_dirs(repo_root: Path) -> list[str]:
    """배포 판정이나 이미지에서 빠진 런타임 선언 폴더."""
    decision = _read(repo_root, DEPLOY_DECISION)
    ignored = {
        line.strip()
        for line in _read(repo_root, IGNORE_FILE).splitlines()
        if line.strip() and not line.startswith("#")
    }
    violations = []
    for name in RUNTIME_DIRS:
        if not (repo_root / name).is_dir():
            violations.append(f"런타임 폴더로 적힌 `{name}/`가 실재하지 않는다")
            continue
        if f"|{name}/" not in decision:
            violations.append(
                f"`{name}/`가 {DEPLOY_DECISION.as_posix()}의 배포 판정 경로에 없다 — "
                f"그 파일만 바꾼 커밋이 배포되지 않고 서버가 옛 내용으로 계속 돈다"
            )
        if name in ignored or f"{name}/" in ignored:
            violations.append(
                f"`{name}/`가 {IGNORE_FILE.as_posix()}에 있다 — 배포돼도 그 파일이 서버에 없다"
            )
    return violations


def unregistered_checkers(repo_root: Path) -> list[str]:
    """CI·pre-commit·진입 문서 중 한 곳이라도 빠진 검사기.

    세 자리를 함께 보는 이유: 하나만 빠져도 그 검사는 **그 경로에서 돌지 않는다.** CI에만 있으면
    커밋 전에 못 잡고, pre-commit에만 있으면 훅을 끈 사람에게서 새고, 진입 문서에 없으면 사람이
    로컬에서 그 관문을 건너뛴다.
    """
    sites = {
        "CI": _read(repo_root, WORKFLOW),
        "pre-commit": _read(repo_root, PRE_COMMIT),
        ENTRY_DOC.name: _read(repo_root, ENTRY_DOC),
    }
    for label, body in sites.items():
        if not body:
            return [f"{label}를 읽을 수 없다 — 이 검사가 공회전한다"]

    violations = []
    checkers = sorted(path.stem for path in (repo_root / "scripts").glob("check_*.py"))
    if not checkers:
        return ["검사기 파일을 하나도 찾지 못했다 — 이 검사가 공회전한다"]
    for name in checkers:
        if name in GATE_EXEMPT:
            continue
        absent = [label for label, body in sites.items() if f"{name}.py" not in body]
        if absent:
            violations.append(
                f"검사기 `{name}`이 {', '.join(absent)}에 걸려 있지 않다 — "
                f"그 경로에서는 이 검사가 돌지 않는다. 걸거나, 걸지 않는 이유를 "
                f"GATE_EXEMPT에 등록할 것"
            )
    return violations


def _module_constants(tree: ast.AST) -> dict[str, str]:
    """모듈 최상단의 `NAME = "글자"` 전부.

    왜 필요한가: DAG 이름은 `@dag(dag_id=...)`와 추적 식별자 두 자리에서 쓰이고, 글자로 두 번
    적으면 한쪽만 고쳐질 수 있다. 그래서 상수로 두는 것이 옳은데, 이 검사가 상수를 풀지 못하면
    **그 DAG가 검사의 눈에서 사라진다** — 실제로 그렇게 두 DAG가 조용히 빠졌다.
    """
    return {
        target.id: node.value.value
        for node in ast.iter_child_nodes(tree)
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
        for target in node.targets
        if isinstance(target, ast.Name) and isinstance(node.value.value, str)
    }


def _dag_ids(repo_root: Path) -> list[str]:
    """`dags/`가 선언한 DAG 식별자 전부 — 글자로 적은 것과 **상수로 둔 것 모두.**"""
    found = []
    for path in sorted((repo_root / DAGS_DIR).rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        constants = _module_constants(tree)
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
                continue
            if node.func.id != "dag":
                continue
            for keyword in node.keywords:
                if keyword.arg != "dag_id":
                    continue
                if isinstance(keyword.value, ast.Constant):
                    found.append(str(keyword.value.value))
                elif isinstance(keyword.value, ast.Name) and keyword.value.id in constants:
                    found.append(constants[keyword.value.id])
    return found


def unregistered_dags(repo_root: Path) -> list[str]:
    """파싱 확인에 등록되지 않은 DAG.

    그 확인은 오케스트레이터 환경에서 DAG가 **실제로 올라가는지**를 보는 유일한 자리다. 새 DAG를
    거기 적지 않으면 그 DAG는 올라가지 않아도 아무도 모른다 — 실제로 자산 배선 때문에 DAG 하나가
    조용히 버려진 적이 있고, 그 확인이 그것을 잡았다.
    """
    test = _read(repo_root, DAG_PARSING_TEST)
    if not test:
        return [f"{DAG_PARSING_TEST.as_posix()}를 읽을 수 없다 — 이 검사가 공회전한다"]
    identifiers = _dag_ids(repo_root)
    if not identifiers:
        return ["DAG 식별자를 하나도 찾지 못했다 — 이 검사가 공회전한다"]
    return [
        f"DAG `{identifier}`가 {DAG_PARSING_TEST.as_posix()}에 없다 — 올라가지 않아도 아무도 모른다"
        for identifier in sorted(set(identifiers))
        if f'"{identifier}"' not in test
    ]


def stale_exemptions(repo_root: Path) -> list[str]:
    """사라진 것을 가리키는 예외.

    예외를 지우지 않으면 그 이름이 다시 생겼을 때 **검사가 영원히 눈감아 준다.**
    """
    violations = []
    tracked = set(_tracked_top_level_dirs(repo_root))
    for name in STRUCTURE_EXEMPT:
        if name not in tracked:
            violations.append(f"STRUCTURE_EXEMPT의 `{name}`이 더 이상 커밋돼 있지 않다")
    checkers = {path.stem for path in (repo_root / "scripts").glob("check_*.py")}
    for name in GATE_EXEMPT:
        if name not in checkers:
            violations.append(f"GATE_EXEMPT의 `{name}`이 더 이상 존재하지 않는다")
    return violations


#: 마케팅 선언이 분야 이름을 쓰는 자리들.
MARKETING_DIR = Path("marketing")
PLATFORM_DECLARATION = MARKETING_DIR / "platforms.toml"
HASHTAG_DECLARATION = MARKETING_DIR / "hashtags.toml"
DIGEST_DECLARATION = MARKETING_DIR / "digest.toml"


def _known_categories() -> tuple[str, ...]:
    """지금 실재하는 분야 이름 — 선언된 것과, 재분류가 아직 닿지 않은 옛 이름."""
    from src.core.services.refinement.categorization import (
        CATEGORY_CHOICES,
        LEGACY_CATEGORIES,
    )

    return tuple(CATEGORY_CHOICES) + tuple(LEGACY_CATEGORIES)


def unknown_marketing_categories(repo_root: Path) -> list[str]:
    """마케팅 선언이 **실재하지 않는 분야 이름**을 들고 있거나, 분야를 빠뜨린 것.

    왜 이것이 조용한가: 분야 이름은 선언 안에서 그냥 글자다. 오타든 낡은 이름이든 그 이름과
    맞는 공고가 **하나도 없을 뿐**이고, 그러면 그 플랫폼의 소재 풀이 비어 회차가 "소재를 찾지
    못했다"로 끝난다 — 고칠 곳이 선언의 한 글자인데 그 사실이 어디에도 나오지 않는다.

    꼬리말과 표시 이름 쪽은 반대 방향으로 조용하다. 분야가 빠지면 기본 꼬리말로, 영문 이름으로
    떨어지므로 아무것도 실패하지 않고, 그 분야의 글만 매일 그 모양으로 나간다.
    """
    import tomllib

    known = set(_known_categories())
    violations: list[str] = []
    for relative in (PLATFORM_DECLARATION, HASHTAG_DECLARATION, DIGEST_DECLARATION):
        try:
            declared = tomllib.loads(_read(repo_root, relative))
        except (OSError, tomllib.TOMLDecodeError) as error:
            violations.append(
                f"{relative.as_posix()}를 읽지 못했다({type(error).__name__}) — "
                f"읽지 못한 것을 통과로 넘기면 이 검사가 조용히 꺼진다"
            )
            continue
        if relative == PLATFORM_DECLARATION:
            for name, platform in declared.get("platforms", {}).items():
                for category in platform.get("prefers", ()):
                    if category not in known:
                        violations.append(
                            f"{relative.as_posix()}의 `{name}.prefers`에 실재하지 않는 분야 "
                            f"`{category}`가 있다 — 그 이름과 맞는 공고는 하나도 없고, 회차는 "
                            f"소재를 찾지 못한 것으로 끝난다. 이름의 단일 출처는 "
                            f"`CATEGORY_CHOICES`다"
                        )
            continue
        if relative == DIGEST_DECLARATION:
            labels = declared.get("labels", {})
            for category in labels:
                if category not in known:
                    violations.append(
                        f"{relative.as_posix()}에 실재하지 않는 분야 `{category}`의 표시 이름이 있다"
                    )
            for category in _known_categories():
                if category not in labels:
                    violations.append(
                        f"{relative.as_posix()}에 분야 `{category}`의 표시 이름이 없다 — 그 분야는 "
                        f"게시물과 카드에 영문 이름 그대로 찍힌다"
                    )
            continue
        if not str(declared.get("default", "")).strip():
            violations.append(
                f"{relative.as_posix()}에 `default` 꼬리말이 없다 — 분야를 모르는 공고가 "
                f"오는 순간 회차가 그 자리에서 죽는다"
            )
        tails = declared.get("hashtags", {})
        for category in tails:
            if category not in known:
                violations.append(
                    f"{relative.as_posix()}에 실재하지 않는 분야 `{category}`의 꼬리말이 있다"
                )
        for category in _known_categories():
            if category not in tails:
                violations.append(
                    f"{relative.as_posix()}에 분야 `{category}`의 꼬리말이 없다 — 그 분야의 "
                    f"글만 조용히 기본 꼬리말을 달고 나간다"
                )
    return violations


#: 평가 지표 선언 파일의 자리. 검사기가 **가리킨 저장소**의 것을 읽어야 한다 — 설치된 모듈의
#: 기본 경로를 읽으면 이 규칙이 `repo_root`를 보지 않게 되고, 그러면 빈 저장소에서도 통과한다.
METRICS_DECLARATION = Path("pipelines") / "evaluation_metrics.toml"


def _declaration(repo_root: Path) -> MetricDeclaration | str:
    """선언을 읽는다. 읽을 수 없으면 그 사유를 문자열로 돌려준다.

    예외로 올리지 않는 이유: 선언을 읽을 수 없는 것도 **위반 목록에 들어갈 사실**이다. 예외가
    되면 검사기 전체가 멈추고, 그러면 나머지 규칙의 결과도 보이지 않는다.
    """
    from src.shared.config.evaluation_metrics import EvaluationMetricsError, load_declaration

    try:
        return load_declaration(repo_root / METRICS_DECLARATION)
    except EvaluationMetricsError as error:
        return str(error)


def unregistered_metrics(repo_root: Path) -> list[str]:
    """선언과 구현이 어긋난 지표.

    어긋나는 방향마다 결과가 다르다. 선언에만 있으면 그 지표는 **돌지 않고**, 돌지 않은 지표는
    나빠지지 않은 것처럼 보인다. 구현에만 있으면 그 지표는 **아무 임계도 없이** 보고서에만
    올라간다. 둘 다 정상으로 보이면서 지키지 않는 상태다.

    예외는 하나뿐이다: `needs_budget`이 참인 지표는 심판을 붙이기 전까지 구현이 없다. 그 자리를
    선언에 미리 적어 두는 것은 예산이 생겼을 때 임계부터 다시 논의하지 않기 위해서다.
    """
    from src.core.services.evaluation.registry import IMPLEMENTED

    declaration = _declaration(repo_root)
    if isinstance(declaration, str):
        return [declaration]
    declared = set(declaration.specs)
    violations = []
    for name in sorted(declared - IMPLEMENTED):
        if declaration.specs[name].needs_budget:
            continue
        violations.append(
            f"지표 `{name}`이 선언에만 있고 구현이 없다 — 돌지 않은 지표는 "
            f"나빠지지 않은 것처럼 보인다"
        )
    for name in sorted(IMPLEMENTED - declared):
        violations.append(
            f"지표 `{name}`에 구현은 있고 선언이 없다 — 아무 임계도 없이 보고서에만 올라간다"
        )
    return violations


def budget_free_default(repo_root: Path) -> list[str]:
    """무예산 경로가 조용히 심판을 얻은 것.

    예산이 필요한 지표에 구현이 붙으면, 그 구현은 기본 묶음에서 돈다 — 기본 묶음은
    `needs_budget`이 거짓인 것들이기 때문이다. 그러면 사람이 누르는 한 번이 공급자 호출을
    일으키고, 그것이 설계가 막으려던 것이다.
    """
    from src.core.services.evaluation.registry import IMPLEMENTED

    declaration = _declaration(repo_root)
    if isinstance(declaration, str):
        return [declaration]
    return [
        f"지표 `{name}`은 예산이 필요한데 기본 묶음에 구현이 있다 — 무예산 회차가 공급자를 부른다"
        for name, spec in sorted(declaration.specs.items())
        if spec.needs_budget and name in IMPLEMENTED
    ]


def unbaselined_metrics(repo_root: Path) -> list[str]:
    """기준선이 있는데 선언과 열이 어긋난 것.

    새 지표에 기준선이 없으면 **그 지표에 대해 관문이 조용히 통과한다**(비교할 대상이 없으므로).
    그것 자체는 처음 재는 지표의 정상 상태라서 여기서 막지 않는다. 막는 것은 반대쪽이다 —
    기준선에 있는데 선언에 없는 열은, 지표를 지우고 기준선을 두고 간 흔적이다.
    """
    import json

    declaration = _declaration(repo_root)
    if isinstance(declaration, str):
        return [declaration]
    directory = repo_root / "evaluation" / "baseline"
    if not directory.is_dir():
        return []
    violations = []
    for file in sorted(directory.glob("*.json")):
        pipeline = file.stem
        declared = set(declaration.for_pipeline(pipeline))
        try:
            recorded = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            violations.append(f"기준선 `{file.as_posix()}`을 읽을 수 없다 — {error}")
            continue
        for name in sorted(set(recorded.get("metrics", {})) - declared):
            violations.append(
                f"기준선 `{file.as_posix()}`의 `{name}`이 선언에 없다 — "
                f"지운 지표의 기준선이 남아 있다"
            )
    return violations


#: 규칙 이름 → 판정 함수. 부류를 더하면 여기 한 줄을 더한다(배선은 그대로다).
RULES = {
    "최상위 폴더": unregistered_directories,
    "런타임 선언": unregistered_runtime_dirs,
    "검사기 배선": unregistered_checkers,
    "DAG 등록": unregistered_dags,
    "낡은 예외": stale_exemptions,
    "평가 지표 등록": unregistered_metrics,
    "무예산 경로": budget_free_default,
    "기준선 정합": unbaselined_metrics,
    "분야 이름": unknown_marketing_categories,
    "스크립트 등록": unregistered_scripts,
}


def check_repo(repo_root: Path) -> list[str]:
    """위반 목록. 비어 있으면 통과."""
    violations: list[str] = []
    for label, rule in RULES.items():
        violations += [f"[{label}] {message}" for message in rule(repo_root)]
    return violations


def required_numeral(count: int) -> str:
    """우리말 수사. 범위를 넘기면 거절한다 — 조용히 통과하면 개수 확인이 꺼진다."""
    numerals = {
        1: "한",
        2: "두",
        3: "세",
        4: "네",
        5: "다섯",
        6: "여섯",
        7: "일곱",
        8: "여덟",
        9: "아홉",
        10: "열",
        11: "열한",
        12: "열두",
    }
    if count not in numerals:
        raise ValueError(f"수사 목록에 없는 개수다: {count}")
    return numerals[count]


#: "DAG <수사> 개" 꼴을 찾는 표현.
COUNT_CLAIM = re.compile(r"DAG (한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|열한|열두) 개")
