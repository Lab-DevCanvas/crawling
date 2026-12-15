"""
`src/api/routers/` 아래의 모든 `.py`(하위 폴더 포함)가 라우터 레이어의 책임 범위를
벗어나지 않았는지 `ast`로 검사한다.

역할/범위: `docs/layer-responsibilities.md`의 하드 규칙을 정적 분석으로 강제한다. 라우터는
"경로·HTTP 메서드·상태코드 선언 + 파라미터를 서비스에 넘기고 결과를 그대로 반환"까지만 한다.
검사하는 규칙은 5가지다.

| 규칙 이름 | 금지하는 것 | 대신 두는 곳 |
|---|---|---|
| `inline_model` | 라우터 파일 안의 `class Foo(BaseModel)` 정의 | `src/api/schemas/<domain>.py` |
| `response_construction` | 핸들러 본문에서 `*Response(...)` / `*Read(...)` 직접 생성 | `src/api/presenters/` |
| `responses_doc` | 라우터 안에서 `responses=` 문서화 dict를 리터럴로 정의 | `src/api/responses/` |
| `http_exception` | 라우터 안의 `raise HTTPException(...)` | 도메인 예외 + `src/api/errors/handlers.py`의 중앙 핸들러 |
| `typed_response` | 반환 애너테이션이 없거나 `dict`/`Any`, `response_model=` 누락 | `src/api/schemas/`의 named 모델 |

정규식이 아니라 `ast`로 파싱하는 이유: 줄바꿈·임포트 별칭 같은 포매팅이 바뀌어도 결과가 흔들리지
않게 하기 위해서다.

규칙 집합은 `RULES` 하나뿐이다 — 구현된 규칙은 곧 CI·pre-commit이 실행하는 규칙이다. 규칙을
"당분간 꺼두는" 장치는 두지 않는다: 새 규칙을 켤 수 없다면 위반한 코드를 고치거나 규칙 자체를
고친다. `--rule <이름>`은 디버깅용으로 한 규칙만 따로 돌려보는 수단이고, 검사 범위를 줄이는
설정이 아니다(검사 연결 현황은 `docs/ci-cd.md`가 단일 출처다).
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

# 규칙 5: 반환 애너테이션으로 쓰면 안 되는(= 타입이 없는 것과 같은) 이름. 첨자 표기(`dict[str, Any]`,
# `Dict[str, int]`)도 바깥 이름만 보고 같이 잡는다.
_UNTYPED_RETURN_NAMES = {"dict", "Dict", "Any", "object", "Mapping", "mapping"}

# 라우트 핸들러임을 알아보는 데코레이터 메서드 이름(`@router.get(...)` 등).
_ROUTE_DECORATOR_METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}

# 구현된 규칙 전체이자 CI·pre-commit이 실행하는 규칙 전체 — 집합은 이것 하나뿐이다.
RULES: tuple[str, ...] = (
    "inline_model",
    "response_construction",
    "responses_doc",
    "http_exception",
    "typed_response",
)


def _base_expr_name(base: ast.expr) -> str | None:
    """베이스 클래스 표현식(`BaseModel`, `pydantic.BaseModel`, `foo.BarSchema` 등)에서
    마지막 식별자(attribute 이름 또는 Name 이름)를 뽑는다. 매칭 안 되면 None."""
    if isinstance(base, ast.Name):
        return base.id
    if isinstance(base, ast.Attribute):
        return base.attr
    return None


#: 모델을 만드는 다른 방법들. 생성자 호출만 보면 이 형태로 전부 빠져나간다.
_CONSTRUCTION_METHODS = frozenset({"model_validate", "model_construct", "parse_obj", "from_orm"})


def _constructed_type_name(func: ast.expr) -> str | None:
    """호출식이 **어떤 타입을 만들고 있는가**를 이름으로 돌려준다.

    세 가지 모양을 같은 기준으로 본다 — `Response(...)`, `module.Response(...)`,
    그리고 `Response.model_validate(...)`. 마지막 형태는 마지막 식별자가 메서드 이름이어서,
    그것만 보면 응답 모델 조립인데도 접미사 검사를 빠져나간다.
    """
    if isinstance(func, ast.Attribute) and func.attr in _CONSTRUCTION_METHODS:
        return _base_expr_name(func.value)
    return _base_expr_name(func)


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


#: 몸통이 없는 응답 클래스. 이 응답을 쓰는 핸들러에는 **응답 모델이 존재하지 않는다.**
#:
#: 왜 규칙의 범위를 바로잡는가: 아래 두 규칙은 "JSON 몸통을 조립하는 자리를 presenter로 모은다"와
#: "그 몸통의 이름을 `response_model=`로 밝힌다"는 규칙이다. 리다이렉트는 몸통이 아니라 **어디로
#: 가라는 지시**이고, 조립할 필드도 적을 이름도 없다. presenter로 옮길 수도 없다 — presenter는
#: 전달 방식을 모르는 순수 함수여야 한다는 규칙이 따로 있다.
#:
#: 예외 목록에 핸들러 이름을 적어 빼지 않는 이유: 그 목록은 자라고, 나중에 **정말 몸통을
#: 돌려주는 핸들러**가 거기 섞여도 아무도 알아채지 못한다.
#:
#: 대신 `response_class=` 선언은 **요구한다** — 빠지면 생성되는 문서가 그 경로를 JSON을
#: 돌려주는 것으로 적고, 그 문서로 만든 클라이언트가 몸통을 파싱하려 든다.
#: `FileResponse`를 넣지 않는 이유: 이 저장소에 그것을 쓰는 자리가 없다. 쓰이지 않는 이름을
#: 미리 넣으면 그 이름이 처음 쓰이는 날 **아무도 규칙을 다시 보지 않는다** — 그때가 바로
#: "이 응답에 모델이 없는 게 맞는가"를 물어야 하는 순간이다.
#:
#: `HTMLResponse`를 넣는 이유: 사람이 브라우저로 여는 화면(`src/api/routers/workbench.py`)은
#: JSON 모델이 아니라 문서 한 장을 돌려준다. 모델이 없으니 `response_model=`을 적을 수 없고,
#: 대신 `response_class=` 선언을 요구받는다 — 문서가 그 경로를 HTML로 적게 하려는 같은 이유다.
#: `CardImageResponse`를 넣는 이유(2026-12-15): 그림 한 장에도 JSON 모델이 없다. 같은 모양으로
#: 이름이 붙은 좁은 클래스(`src/api/responses/card_image.py`)를 두어, 면제가 "카드 그림"에만
#: 걸리게 했다 — 범용 `FileResponse`를 넣었다면 아무 핸들러나 기계의 어떤 파일이든 돌려줘도
#: 통과했을 것이다.
#: `SpreadsheetResponse`를 넣는 이유(2026-11-25): 엑셀 파일 하나에는 JSON 모델이 없다. 그래서
#: `response_model=`을 적을 수 없고, 대신 `response_class=` 선언을 요구받는다 — 문서가 그 경로를
#: 파일로 적게 하려는 같은 이유다.
#:
#: **범용 `Response`를 넣지 않았다.** 넣으면 아무 핸들러나 임의의 응답을 조립해도 통과하고,
#: 그것이 이 규칙이 막으려던 것이다. 이름이 붙은 좁은 클래스(`src/api/responses/spreadsheet.py`)를
#: 두어 면제가 엑셀 내려받기에만 걸리게 했다.
BODILESS_RESPONSE_CLASSES: frozenset[str] = frozenset(
    {"RedirectResponse", "HTMLResponse", "SpreadsheetResponse", "CardImageResponse"}
)


def _find_response_constructions(tree: ast.AST, path: Path) -> list[str]:
    violations = []
    # 몸통이 없는 응답 클래스는 응답 **모델**이 아니다 — 조립할 필드가 없고 presenter로
    # 옮길 수도 없다(presenter는 전달 방식을 모르는 순수 함수여야 한다). 이름 모양만 같아서
    # 걸리던 것이므로 규칙의 적용 범위를 바로잡는다(위 BODILESS_RESPONSE_CLASSES 참고).
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if not _is_route_handler(node):
            continue
        for inner in ast.walk(node):
            if not isinstance(inner, ast.Call):
                continue
            func = inner.func
            # 호출 대상이 `meta.HealthResponse(...)`처럼 점 표기면 `ast.Name`이 아니다. 이름만
            # 보고 포기하면 그 형태와 `HealthResponse.model_validate(...)`가 모두 빠져나간다 —
            # 둘 다 리팩터 중에 자연히 나오는 모양이다. 밑바탕 이름을 끌어내 같은 기준으로 본다.
            name = _constructed_type_name(func)
            if name is None or not name.endswith(_RESPONSE_TYPE_SUFFIXES):
                continue
            # 몸통 없는 응답은 이름 모양만 같아서 걸린다 — 위 상수의 설명 참고.
            if name in BODILESS_RESPONSE_CLASSES:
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
        targets: list[ast.expr]
        value: ast.expr | None
        if isinstance(node, ast.Assign):
            targets, value = list(node.targets), node.value
        elif isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        else:
            continue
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


def _route_decorators(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.Call]:
    """함수에 달린 라우트 데코레이터(`@router.get(...)` 등)의 Call 노드들."""
    calls = []
    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Call):
            func = decorator.func
            if isinstance(func, ast.Attribute) and func.attr in _ROUTE_DECORATOR_METHODS:
                calls.append(decorator)
    return calls


def _is_none_annotation(annotation: ast.expr) -> bool:
    """`-> None`(응답 본문이 없는 204 핸들러)인지."""
    return isinstance(annotation, ast.Constant) and annotation.value is None


def _declares_bodiless_response(decorators: list[ast.Call]) -> bool:
    """데코레이터가 몸통 없는 응답 클래스를 선언했는가."""
    for decorator in decorators:
        for keyword in decorator.keywords:
            if keyword.arg != "response_class":
                continue
            name = (
                _base_expr_name(keyword.value)
                if isinstance(keyword.value, ast.Name | ast.Attribute)
                else None
            )
            if name in BODILESS_RESPONSE_CLASSES:
                return True
    return False


def _find_untyped_responses(tree: ast.AST, path: Path) -> list[str]:
    """반환 애너테이션이 없거나 타입이 없는 `dict`/`Any`인 핸들러, `response_model=`을 빠뜨린
    데코레이터를 잡는다. 본문이 없는 `-> None` 핸들러(204)는 `response_model`이 필요 없다."""
    violations = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        decorators = _route_decorators(node)
        if not decorators:
            continue

        annotation = node.returns
        if annotation is None:
            violations.append(
                f"{path}:{node.lineno}: 라우트 핸들러 `{node.name}`에 반환 타입 애너테이션이 없음 — "
                f"src/api/schemas/<domain>.py의 named 모델(또는 본문 없는 응답이면 None)을 붙일 것"
            )
            continue
        if _is_none_annotation(annotation):
            continue
        # 몸통이 없는 응답에는 응답 모델이 존재하지 않는다(위 상수의 설명 참고). 그 대신
        # `response_class=`로 선언했는지를 요구한다 — 빠지면 생성되는 문서가 그 경로를 JSON을
        # 돌려주는 것으로 적고, 그 문서를 보고 만든 클라이언트가 몸통을 파싱하려 한다.
        if _declares_bodiless_response(decorators):
            continue

        base = annotation.value if isinstance(annotation, ast.Subscript) else annotation
        name = _base_expr_name(base) if isinstance(base, ast.Name | ast.Attribute) else None
        if name in BODILESS_RESPONSE_CLASSES:
            violations.append(
                f"{path}:{node.lineno}: 라우트 핸들러 `{node.name}`이 `{name}`을 돌려주면서 "
                f"데코레이터에 `response_class=`를 선언하지 않음 — 선언하지 않으면 생성되는 "
                f"문서가 그 경로를 JSON을 돌려주는 것으로 적는다"
            )
            continue
        if name in _UNTYPED_RETURN_NAMES:
            violations.append(
                f"{path}:{node.lineno}: 라우트 핸들러 `{node.name}`이 타입 없는 `{name}`을 반환함 — "
                f"src/api/schemas/<domain>.py의 named 모델로 선언할 것"
            )
            continue

        for decorator in decorators:
            if not any(keyword.arg == "response_model" for keyword in decorator.keywords):
                violations.append(
                    f"{path}:{decorator.lineno}: 라우트 핸들러 `{node.name}`의 데코레이터에 "
                    f"`response_model=`이 없음 — 반환 타입과 같은 named 모델을 명시할 것"
                )
    return violations


_RULE_IMPLEMENTATIONS = {
    "inline_model": _find_inline_models,
    "response_construction": _find_response_constructions,
    "responses_doc": _find_responses_docs,
    "http_exception": _find_http_exceptions,
    "typed_response": _find_untyped_responses,
}


def check_file(path: Path, rules: tuple[str, ...] = RULES) -> list[str]:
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


def check_directory(directory: Path, rules: tuple[str, ...] = RULES) -> list[str]:
    violations: list[str] = []
    if not directory.exists():
        return violations
    # 하위 폴더까지 재귀한다 — 라우터를 폴더로 묶으면 규칙이 통째로 꺼지는 구멍을 만들지 않는다.
    for path in sorted(directory.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        # 패키지 표시용 빈 `__init__.py`는 검사해도 걸릴 것이 없으므로 따로 빼지 않는다.
        # 예전에는 이름만 보고 통째로 건너뛰었는데, 그러면 `routers/<도메인>/__init__.py`에 라우터를
        # 두는 흔한 구성에서 **규칙 다섯 개가 전부 꺼졌다**. 바로 위 주석이 막겠다고 적은 구멍을
        # 그 한 줄이 다시 열고 있었다.
        violations.extend(check_file(path, rules=rules))
    return violations
