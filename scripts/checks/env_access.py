"""
환경변수를 `Settings` 밖에서 직접 읽는 코드가 있는지 검사한다.

역할/범위: 이 저장소에서 환경변수의 이름·기본값을 정하는 곳은 `src/shared/config/settings.py`의
`Settings` 하나다(docs/secrets-and-config.md). 다른 파일이 `os.environ`/`os.getenv`로 값을 직접
읽으면 그 키는 `Settings`에도 `.env.example`에도 없이 존재할 수 있고, 그러면 저장소를 clone한
사람이 "무엇을 채워야 하는가"를 `.env.example`만 보고는 알 수 없게 된다 — `.env.example`과
`Settings`의 1:1 정렬을 검증하는 `tests/unit/test_env_example_alignment.py`는 두 목록을 비교할 뿐
목록 **밖**에서 읽히는 키는 볼 수 없으므로, 그 구멍을 이 검사가 막는다.

검사 대상은 저장소의 파이썬 코드 전부(`src/`, `scripts/`, `tests/`)다. 테스트도 대상이다.

## 읽기와 쓰기를 가른다

이 규칙이 막는 것은 **읽기**다 — 위 문단이 말하는 구멍은 "목록 밖의 키가 읽힌다"는 것이고,
값을 **넣는** 코드는 그 구멍을 만들지 않는다(넣는 키는 `Settings`가 읽어야 쓸모가 있으므로 결국
목록 안에 있다).

쓰기를 막는 이유는 따로 있다: **pytest가 수집하는 파일**에서 격리 없이 프로세스 환경을 바꾸면 그
변경이 다른 테스트로 새어 나간다. 그래서 그쪽은 `monkeypatch.setenv()`를 쓴다. 그 이유는 수집되는
파일에만 성립한다 — 자기 프로세스를 직접 띄우는 프로그램(`tests/rehearsal/`의 예행연습처럼)에는
새어 나갈 다른 테스트가 없고, 그 프로그램이 서버에 설정을 주는 **유일한 통로가 프로세스 환경**이다.

그래서 판정이 둘이다: 읽기는 `EXEMPT` 밖 어디서든 위반, 쓰기는 **pytest가 수집하는 파일에서만**
위반. 한쪽을 다른 쪽의 이유로 막으면, 막는 이유가 성립하지 않는 자리에서 규칙이 할 수 있는 일을
없애는 데만 쓰인다.

**검사 대상에서 빼는 것과 그 이유**: `EXEMPT`의 `src/shared/config/settings.py`는 규칙이 말하는
"단일 진입점" 그 자체다 — 어딘가 한 곳은 실제로 프로세스 환경을 읽어야 하고, 이 규칙은 그 한 곳을
여기로 고정하는 규칙이지 환경변수 읽기를 없애는 규칙이 아니다. 유예가 아니라 규칙의 정의다.
`dags/_config.py`와 회차 연기 이미지의 진입점도 같은 이유다 — 그 환경에는 `Settings`를 불러올
의존성이 없고(각각 오케스트레이터 환경과 두 파일뿐인 연기 이미지), 그 환경의 "한 곳"이 바로
그 파일이다. 그 밖은 검출 대상 코드를 담고 있어야 하는 이 검사기 자신·테스트·위반 픽스처다.

**규칙의 범위**: 이 규칙이 다루는 것은 **이 저장소가 정의하는 설정 키**다. 실행 호스트가 자기
사실을 알리려고 넣는 변수(`HOST_DEFINED`: `GITHUB_ACTIONS`, `CI`)는 값을 정하는 쪽이 저장소가
아니므로 `Settings` 필드도 `.env.example` 줄도 만들 수 없고, 그래서 대상이 아니다. 파일 단위
유예가 아니라 **무엇이 설정 키인가**의 정의다 — 이름을 상수로 적은 읽기만 해당하고, 키를
변수로 넘기면 무엇을 읽는지 알 수 없으므로 그대로 위반이다.

## `.env`를 **언제** 올리는가

같은 구멍이 반대 방향으로도 난다. `load_dotenv()`를 모듈 바닥에 두면 그 파일을 **불러오기만
해도** `.env`의 값이 프로세스 환경에 들어앉고, 그 변경은 되돌려지지 않는다. 그러면 같은
프로세스에서 나중에 도는 코드가 자기가 주지 않은 설정을 보게 되는데, 그게 시험이면 시험은
자기가 세운 상태가 아닌 것을 보고 판정하고, 운영 자격증명을 담은 `.env`에서는 운영 저장소를
가리킨다. 그래서 이 호출이 놓일 자리는 **함수 안**이다 — 사람이 그 프로그램을 실행할 때만
환경이 바뀐다. 실제로 그 모양이 수집 신뢰성 시험을 통해 다른 시험을 깨뜨렸다.

`ast`로 검사한다 — 대상이 문서 텍스트가 아니라 파이썬 코드의 실제 호출이기 때문이다. 문자열로만
`os.environ`을 언급하는 docstring·주석(예: `Settings`의 모듈 docstring)은 위반이 아니다.

CI 연결은 `.github/workflows/ci.yml`과 `.pre-commit-config.yaml`에 있다 — 검사 목록 전체는
`docs/ci-cd.md` 참고.
"""

from __future__ import annotations

import ast
from pathlib import Path

from scripts.checks.scope import iter_files

# `os.<name>` 형태로 프로세스 환경을 직접 건드리는 이름.
OS_ENV_ATTRS: frozenset[str] = frozenset({"environ", "getenv", "putenv", "unsetenv"})

#: 값을 **넣는** 쪽의 이름. 읽기만 하는 이름과 가른다 — 머리말 참고.
OS_ENV_WRITE_ATTRS: frozenset[str] = frozenset({"putenv", "unsetenv"})

#: `os.environ`을 쓰기로 쓰는 호출. 그 밖의 접근은 읽기로 본다.
ENVIRON_WRITE_METHODS: frozenset[str] = frozenset({"update", "setdefault", "pop", "clear"})

# `migrations`를 넣는 이유: 그 폴더의 실행 환경 파일은 접속 문자열을 다루는 **가장 전형적인
# 자리**이고, 그 파일 자신이 "이 저장소는 환경변수를 Settings 밖에서 읽는 것을 검사기로 막는다"고
# 적는다 — 정작 그 검사를 받지 않고 있었다.
DEFAULT_ROOTS: tuple[str, ...] = ("src", "scripts", "tests", "migrations", "dags")

PY_SUFFIXES: frozenset[str] = frozenset({".py"})

# 규칙이 지목하는 단일 진입점 자신과, 검출 대상 코드를 담아야 하는 파일들.
EXEMPT: frozenset[str] = frozenset(
    {
        "src/shared/config/settings.py",
        "dags/_config.py",
        # 회차 연기 이미지의 진입점 둘. 그 이미지에는 이 두 파일과 콘솔 가드만 들어 있어
        # `Settings`가 존재하지 않는다 — 규칙은 "읽는 곳을 하나로 고정한다"는 규칙이고,
        # 이 이미지에서 그 하나가 바로 이 파일들이다. 여기서 읽는 키는 이 테스트만 쓰는
        # 손잡이(`STUB_*`)이므로 `.env.example`의 대상도 아니다.
        "tests/dags/stub/run_collectors.py",
        "tests/dags/stub/record_pipeline_run.py",
        "scripts/checks/env_access.py",
        "scripts/check_env_access.py",
        "tests/unit/test_env_access.py",
        "tests/fixtures/bad_env_access.py",
        # RAG 기계 안에서 도는 감시다. 그 기계에는 이 저장소가 **설치되지 않는다** —
        # 배포가 이 파일과 보내는 모듈만 `/opt/taco-rag-maintenance/`에 평평하게 올리고,
        # 거기에는 `src/`도 그 의존성도 없다. 규칙이 말하는 "환경이 갈린 곳에서는 그 환경의
        # 한 곳이 진입점이다"가 그대로 해당한다. 여기서 읽는 키는 하나(`FAILURE_WEBHOOK_URL`)
        # 이고 `.env.example`에 이미 있다.
        "scripts/watch_rag_machine.py",
        # 오케스트레이터 기계의 감시도 같다. 그 기계의 시스템 파이썬에는 `Settings`의 의존성이 없다.
        # 읽는 키는 `FAILURE_WEBHOOK_URL`과 systemd가 넣는 `STATE_DIRECTORY`다.
        "scripts/watch_orchestrator_machine.py",
        # 자식 셸에게 넘길 **프로세스 환경을 만드는** 시험이다. 설정을 읽는 것이 아니라
        # 렌더러에게 줄 환경을 꾸미는 것이고(선언한 키만 지우고 채운다), 환경을 통째로
        # 비우면 셸과 `sed`가 그 환경에서 죽어 렌더러의 결함처럼 보인다.
        "tests/unit/test_rag_env_declaration.py",
    }
)


#: **이 저장소가 정의하지 않는** 변수들. 실행 호스트가 자기 사실을 알리려고 넣는 것이고,
#: 값을 정하는 쪽도 저장소가 아니다 — `Settings` 필드로도 `.env.example`로도 만들 수 없다.
#: 그래서 이 규칙의 대상이 아니다. 규칙은 "저장소의 설정 키를 읽는 곳을 하나로 고정한다"이고,
#: 호스트가 자기를 밝히는 신호는 설정 키가 아니다.
HOST_DEFINED: frozenset[str] = frozenset({"GITHUB_ACTIONS", "CI"})


def _only_reads_host_facts(node: ast.Attribute, parents: dict[int, ast.AST]) -> bool:
    """그 접근이 `HOST_DEFINED` 변수 하나만 읽는가.

    `os.environ.get("GITHUB_ACTIONS")`과 `os.environ["CI"]` 둘 다 본다. 키를 변수로 넘기는
    꼴(`os.environ.get(name)`)은 무엇을 읽는지 여기서 알 수 없으므로 봐주지 않는다.
    """
    parent = parents.get(id(node))
    key: ast.expr | None = None
    if isinstance(parent, ast.Subscript):
        key = parent.slice
    elif isinstance(parent, ast.Attribute) and parent.attr in {"get", "setdefault"}:
        call = parents.get(id(parent))
        if isinstance(call, ast.Call) and call.args:
            key = call.args[0]
    return isinstance(key, ast.Constant) and key.value in HOST_DEFINED


def _violation(label: str, lineno: int, expression: str) -> str:
    return (
        f"{label}:{lineno}: 환경변수를 직접 읽는다(`{expression}`) — "
        f"`src/shared/config`의 `get_settings()`로 읽고, 새 키는 `Settings` 필드와 "
        f"`.env.example`에 함께 추가할 것"
    )


def _write_violation(label: str, lineno: int, expression: str) -> str:
    return (
        f"{label}:{lineno}: 수집되는 테스트가 프로세스 환경을 직접 바꾼다(`{expression}`) — "
        f"pytest의 `monkeypatch.setenv()`를 쓸 것(격리되지 않은 변경은 다른 테스트로 새어 나간다)"
    )


def _called_name(func: ast.expr) -> str | None:
    """호출된 이름을 한 조각으로 돌려준다. `dotenv.load_dotenv(...)`도 같은 이름으로 본다."""
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _dotenv_violation(label: str, lineno: int) -> str:
    return (
        f"{label}:{lineno}: `.env`를 모듈 바닥에서 올린다(`load_dotenv`) — "
        f"불러오기만 해도 프로세스 환경이 바뀌고 되돌려지지 않는다. "
        f"`scripts/env_file.py`의 `load_env_file()`을 진입점(`main()`) 안에서 부를 것"
    )


def _inside_function(node: ast.AST, parents: dict[int, ast.AST]) -> bool:
    """이 노드가 함수 본문 안에 있는가 — 모듈 바닥 호출과 가르는 경계다."""
    current = parents.get(id(node))
    while current is not None:
        if isinstance(current, ast.FunctionDef | ast.AsyncFunctionDef):
            return True
        current = parents.get(id(current))
    return False


def collected_by_pytest(relative: str) -> bool:
    """pytest가 이 파일을 수집하는가 — 쓰기 판정의 경계다(머리말 참고)."""
    name = relative.replace("\\", "/").rsplit("/", 1)[-1]
    return name == "conftest.py" or (name.startswith("test_") and name.endswith(".py"))


def _writes_environ(node: ast.Attribute, parents: dict[int, ast.AST]) -> bool:
    """`os.environ`에 대한 이 접근이 값을 넣는 쪽인가."""
    parent = parents.get(id(node))
    if isinstance(parent, ast.Subscript):
        # `os.environ["X"] = v` 와 `del os.environ["X"]`.
        grandparent = parents.get(id(parent))
        if isinstance(grandparent, ast.Assign | ast.AugAssign | ast.AnnAssign | ast.Delete):
            return True
        return isinstance(grandparent, ast.withitem)
    if isinstance(parent, ast.Attribute) and parent.attr in ENVIRON_WRITE_METHODS:
        return True
    return False


def check_file(path: Path, display: str | None = None) -> list[str]:
    """파일 하나에서 `Settings` 밖의 환경변수 직접 접근을 찾아 위반 메시지 목록을 반환한다."""
    label = display or str(path)
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, OSError, SyntaxError):
        return []

    os_names = _names_of_os(tree)
    # 부모를 미리 모아 둔다 — `os.environ["X"] = v`가 읽기인지 쓰기인지는 **그 접근을 감싼
    # 문장**이 정하고, ast는 자식에서 부모로 올라가는 길을 주지 않는다.
    parents = {id(child): node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    violations: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and node.attr in OS_ENV_ATTRS
            and isinstance(node.value, ast.Name)
            and node.value.id in os_names
        ):
            violations.extend(_attribute_violations(label, node, parents))
        elif (
            isinstance(node, ast.Call)
            and _called_name(node.func) == "load_dotenv"
            and not _inside_function(node, parents)
        ):
            violations.append(_dotenv_violation(label, node.lineno))
        elif isinstance(node, ast.ImportFrom) and node.module == "os":
            violations.extend(_import_violations(label, node))
    return sorted(set(violations))


def _names_of_os(tree: ast.AST) -> set[str]:
    """`os`를 가리키는 이름 전부. `"os"`로 고정해 두면 `import os as _o` 한 줄로 검사가 꺼진다."""
    aliases = {
        alias.asname
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
        if alias.name == "os" and alias.asname
    }
    return {"os", *aliases}


def _attribute_violations(
    label: str, node: ast.Attribute, parents: dict[int, ast.AST]
) -> list[str]:
    """`os.environ`·`os.getenv` 꼴의 접근 하나."""
    expression = f"os.{node.attr}"
    writing = node.attr in OS_ENV_WRITE_ATTRS or (
        node.attr == "environ" and _writes_environ(node, parents)
    )
    if writing:
        written = _write_violation(label, node.lineno, expression)
        return [written] if collected_by_pytest(label) else []
    if _only_reads_host_facts(node, parents):
        return []
    return [_violation(label, node.lineno, expression)]


def _import_violations(label: str, node: ast.ImportFrom) -> list[str]:
    """`from os import ...` 한 줄. 들여온 뒤 어떻게 쓸지는 알 수 없으므로 읽기로 본다."""
    found = []
    for alias in node.names:
        if alias.name not in OS_ENV_ATTRS:
            continue
        expression = f"from os import {alias.name}"
        if alias.name not in OS_ENV_WRITE_ATTRS:
            found.append(_violation(label, node.lineno, expression))
        elif collected_by_pytest(label):
            found.append(_write_violation(label, node.lineno, expression))
    return found


def check_repo(repo_root: Path, roots: tuple[str, ...] = DEFAULT_ROOTS) -> list[str]:
    """`roots` 아래의 파이썬 파일 전체를 검사해 위반 메시지 목록을 반환한다.

    순회 규칙(커밋되지 않는 경로·에이전트 로컬 도구 설정 제외)은 `scripts/checks/scope.py`가 소유한다.
    """
    violations: list[str] = []
    for path, relative in iter_files(repo_root, roots, PY_SUFFIXES, EXEMPT):
        violations.extend(check_file(path, display=relative))
    return violations
