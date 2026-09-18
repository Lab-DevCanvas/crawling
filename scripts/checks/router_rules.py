"""
`src/api/routers/*.py`가 라우터 레이어의 책임 범위를 벗어나지 않았는지 `ast`로 검사한다.

역할/범위: `docs/layer-responsibilities.md`의 하드 규칙을 정적 분석으로 강제한다. 라우터는
"경로·HTTP 메서드·상태코드 선언 + 파라미터를 서비스에 넘기고 결과를 그대로 반환"까지만 한다.
검사하는 규칙은 4가지다.

| 규칙 이름 | 금지하는 것 | 대신 두는 곳 |
|---|---|---|
| `inline_model` | 라우터 파일 안의 `class Foo(BaseModel)` 정의 | `src/api/schemas/<domain>.py` |
| `response_construction` | 핸들러 본문에서 `*Response(...)` / `*Read(...)` 직접 생성 | `src/api/presenters/` |
| `responses_doc` | 라우터 안에서 `responses=` 문서화 dict를 리터럴로 정의 | `src/api/responses/` |
| `http_exception` | 라우터 안의 `raise HTTPException(...)` | 도메인 예외 + `src/api/errors/handlers.py`의 중앙 핸들러 |

정규식이 아니라 `ast`로 파싱하는 이유: 줄바꿈·임포트 별칭 같은 포매팅이 바뀌어도 결과가 흔들리지
않게 하기 위해서다.

`DEFAULT_RULES`는 CI·pre-commit이 실행하는 규칙 집합이고, `ALL_RULES`는 구현된 전체 규칙이다.
현재는 두 집합이 같다 — 새 규칙을 구현했지만 기존 코드에 위반이 남아 있는 동안에는 `ALL_RULES`에만
넣고 `DEFAULT_RULES`에서는 빼둔다(검사 연결 현황은 `docs/ci-cd.md`가 단일 출처다).
"""

from __future__ import annotations

import ast
from pathlib import Path

# ---------------------------------------------------------------------------
# 규칙 1: 인라인 pydantic 모델 정의 금지
# ---------------------------------------------------------------------------
# BaseModel을 가리킬 가능성이 있는 베이스 클래스 표현들 — `pydantic.BaseModel`, `BaseModel`,
# 이미 프로젝트 스키마 파일에서 정의된 다른 pydantic 모델을 상속하는 경우까지 넓게 잡는다
# (예: `class Foo(SomeSchema):` 도 "라우터 안에서 모델을 새로 정의"하는 패턴이므로 금지 대상).
# 다만 순수 오탐을 줄이기 위해, 이름 자체가 pydantic류로 보이는 것만 잡는다.
_BASEMODEL_NAMES = {"BaseModel"}
_SUSPICIOUS_SUFFIXES = ("Base", "Model", "Schema", "Response", "Request")

# 규칙 2: 핸들러 본문에서 직접 생성하면 안 되는 응답 타입의 이름 접미사.
_RESPONSE_TYPE_SUFFIXES = ("Response", "Read")

# 규칙 3: `responses=` 문서화 dict임을 알아보는 모듈 상수 이름 접미사.
_RESPONSES_DOC_SUFFIXES = ("_RESPONSE", "_RESPONSES")

# 라우트 핸들러임을 알아보는 데코레이터 메서드 이름(`@router.get(...)` 등).
_ROUTE_DECORATOR_METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}

ALL_RULES: tuple[str, ...] = (
    "inline_model",
    "response_construction",
    "responses_doc",
    "http_exception",
)

# CI가 실제로 실행하는 규칙 — 현재는 구현된 규칙 전부가 켜져 있다(`ALL_RULES`와 동일한 집합을
# 의도적으로 따로 적는다: 새 규칙을 구현했는데 아직 위반이 남아 있는 동안에는 `ALL_RULES`에만
# 넣고 여기서는 빼둘 수 있어야 하기 때문이다 — docs/ci-cd.md 참고).
DEFAULT_RULES: tuple[str, ...] = (
    "inline_model",
    "response_construction",
    "responses_doc",
    "http_exception",
)


def _base_expr_name(base: ast.expr) -> str | None:
    """베이스 클래스 표현식(`BaseModel`, `pydantic.BaseModel`, `foo.BarSchema` 등)에서
    마지막 식별자(attribute 이름 또는 Name 이름)를 뽑는다. 매칭 안 되면 None."""
    if isinstance(base, ast.Name):
        return base.id
    if isinstance(base, ast.Attribute):
        return base.attr
    return None


def _is_model_base(base: ast.expr) -> bool:
    name = _base_expr_name(base)
    if name is None:
        return False
    if name in _BASEMODEL_NAMES:
        return True
    return name.endswith(_SUSPICIOUS_SUFFIXES)


def _is_route_handler(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """함수가 `@router.get(...)` 같은 라우트 데코레이터를 달고 있는지."""
    for decorator in node.decorator_list:
        func = decorator.func if isinstance(decorator, ast.Call) else decorator
        if isinstance(func, ast.Attribute) and func.attr in _ROUTE_DECORATOR_METHODS:
            return True
    return False


def _find_inline_models(tree: ast.AST, path: Path) -> list[str]:
    violations = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and any(_is_model_base(base) for base in node.bases):
            violations.append(
                f"{path}:{node.lineno}: 라우터 파일 안에 pydantic 모델 `{node.name}`이 인라인으로 정의됨 — "
                f"src/api/schemas/<domain>.py로 옮길 것"
            )
    return violations


def _find_response_constructions(tree: ast.AST, path: Path) -> list[str]:
    violations = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if not _is_route_handler(node):
            continue
        for inner in ast.walk(node):
            if not isinstance(inner, ast.Call):
                continue
            func = inner.func
            name = func.id if isinstance(func, ast.Name) else None
            if name is None or not name.endswith(_RESPONSE_TYPE_SUFFIXES):
                continue
            violations.append(
                f"{path}:{inner.lineno}: 라우트 핸들러 `{node.name}` 본문에서 응답 모델 "
                f"`{name}`을 직접 생성함 — 조립은 src/api/presenters/에서 할 것"
            )
    return violations


def _is_responses_doc_literal(value: ast.expr | None) -> bool:
    """`responses=`에 넘기는 dict 리터럴인지(`{**A, **B}`로 기존 상수를 합치는 것은 허용)."""
    if not isinstance(value, ast.Dict):
        return False
    # 키가 전부 None이면 `{**A, **B}` 형태의 병합일 뿐 새 문서화를 정의하는 것이 아니다.
    return any(key is not None for key in value.keys)


def _find_responses_docs(tree: ast.AST, path: Path) -> list[str]:
    violations = []
    for node in ast.walk(tree):
        # (1) 데코레이터에 dict 리터럴을 바로 넘기는 경우: @router.get(..., responses={...})
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg == "responses" and _is_responses_doc_literal(keyword.value):
                    violations.append(
                        f"{path}:{keyword.value.lineno}: 라우터 안에서 `responses=` 문서화 dict를 "
                        f"리터럴로 정의함 — src/api/responses/<router>.py로 옮길 것"
                    )
        # (2) 라우터 파일 안에 문서화 dict를 모듈 상수로 정의하는 경우
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets, value = list(node.targets), node.value
        elif isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        if not _is_responses_doc_literal(value):
            continue
        for target in targets:
            if isinstance(target, ast.Name) and target.id.upper().endswith(_RESPONSES_DOC_SUFFIXES):
                violations.append(
                    f"{path}:{node.lineno}: 라우터 안에서 `responses=` 문서화 dict "
                    f"`{target.id}`를 정의함 — src/api/responses/<router>.py로 옮길 것"
                )
    return violations


def _find_http_exceptions(tree: ast.AST, path: Path) -> list[str]:
    violations = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Raise) or node.exc is None:
            continue
        exc = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
        name = _base_expr_name(exc) if isinstance(exc, ast.Name | ast.Attribute) else None
        if name == "HTTPException":
            violations.append(
                f"{path}:{node.lineno}: 라우터에서 `raise HTTPException` — 도메인 예외(AppError "
                f"서브클래스)를 올리고 src/api/errors/handlers.py의 중앙 핸들러가 변환하게 할 것"
            )
    return violations


_RULE_IMPLEMENTATIONS = {
    "inline_model": _find_inline_models,
    "response_construction": _find_response_constructions,
    "responses_doc": _find_responses_docs,
    "http_exception": _find_http_exceptions,
}


def check_file(path: Path, rules: tuple[str, ...] = DEFAULT_RULES) -> list[str]:
    """라우터 파일 하나를 파싱해 `rules`에 해당하는 위반 메시지 목록을 반환한다."""
    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as exc:
        return [f"{path}: 파싱 실패({exc})"]

    violations: list[str] = []
    for rule in rules:
        violations.extend(_RULE_IMPLEMENTATIONS[rule](tree, path))
    return violations


def check_directory(directory: Path, rules: tuple[str, ...] = DEFAULT_RULES) -> list[str]:
    violations: list[str] = []
    if not directory.exists():
        return violations
    for path in sorted(directory.glob("*.py")):
        if path.name == "__init__.py":
            continue
        violations.extend(check_file(path, rules=rules))
    return violations
