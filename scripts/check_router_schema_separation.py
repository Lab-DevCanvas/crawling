"""
`src/api/routers/*.py`에 pydantic `BaseModel` 서브클래스가 인라인으로 정의돼 있지 않은지 검사한다.

역할/범위: docs/layer-responsibilities.md의 하드 규칙("모든 요청/응답 pydantic 모델은
`src/api/schemas/<domain>.py`에 둔다 — 라우터 파일에 인라인 정의 금지")을 CI에서 강제하는
정적 분석 스크립트다. `dashboard.py`/`metrics.py`가 이 규칙에서 벗어났던 것을 계기로 추가됐다
(logs/layer-responsibilities.md 참고).

정규식 대신 `ast` 모듈로 파싱한다 — 포매팅(줄바꿈, 임포트 별칭 등)이 바뀌어도 흔들리지 않게
하기 위해서다. 검사 대상은 "라우터 파일 안에서 정의된 클래스 중, `BaseModel`(또는 그 서브클래스로
보이는 이름)을 상속한 것"이다 — import된 스키마 클래스를 *사용*하는 것은 당연히 허용되고, 오직
그 파일 안에서 `class Foo(BaseModel): ...` 형태로 새로 *정의*하는 것만 위반으로 잡는다.

실행법:
    python scripts/check_router_schema_separation.py [디렉터리...]

인자를 생략하면 `src/api/routers/`를 검사한다. 위반이 있으면 각 위반을 stderr에 출력하고
exit code 1로 종료한다(위반 없으면 0).
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

try:  # Windows 기본 콘솔 코드페이지(cp949/gbk 등)에서 한글 print가 UnicodeEncodeError로 죽는 것을 방지
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TARGET = REPO_ROOT / "src" / "api" / "routers"

# BaseModel을 가리킬 가능성이 있는 베이스 클래스 표현들 — `pydantic.BaseModel`, `BaseModel`,
# 이미 프로젝트 스키마 파일에서 정의된 다른 pydantic 모델을 상속하는 경우까지 넓게 잡는다
# (예: `class Foo(SomeSchema):` 도 "라우터 안에서 모델을 새로 정의"하는 패턴이므로 금지 대상).
# 다만 순수 오탐을 줄이기 위해, 이름 자체가 pydantic류로 보이는 것만 잡는다:
#   - `BaseModel`
#   - `pydantic.BaseModel` / `<alias>.BaseModel`
#   - 흔한 프로젝트 컨벤션인 `*Base`, `*Model`, `*Schema`, `*Response`, `*Request` 접미사
_BASEMODEL_NAMES = {"BaseModel"}
_SUSPICIOUS_SUFFIXES = ("Base", "Model", "Schema", "Response", "Request")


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


class _RouterModelVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.violations: list[ast.ClassDef] = []

    def visit_ClassDef(self, node: ast.ClassDef) -> None:  # noqa: N802 (ast visitor naming convention)
        if any(_is_model_base(base) for base in node.bases):
            self.violations.append(node)
        self.generic_visit(node)


def check_file(path: Path) -> list[str]:
    """`path`(라우터 파일 하나)를 파싱해 인라인 모델 정의 위반 메시지 목록을 반환한다."""
    source = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as exc:
        return [f"{path}: 파싱 실패({exc})"]

    visitor = _RouterModelVisitor()
    visitor.visit(tree)
    return [
        f"{path}:{node.lineno}: 라우터 파일 안에 pydantic 모델 `{node.name}`이 인라인으로 정의됨 — "
        f"src/api/schemas/<domain>.py로 옮길 것"
        for node in visitor.violations
    ]


def check_directory(directory: Path) -> list[str]:
    violations: list[str] = []
    if not directory.exists():
        return violations
    for path in sorted(directory.glob("*.py")):
        if path.name == "__init__.py":
            continue
        violations.extend(check_file(path))
    return violations


def main(argv: list[str]) -> int:
    targets = [Path(arg) for arg in argv] if argv else [DEFAULT_TARGET]
    all_violations: list[str] = []
    for target in targets:
        if target.is_dir():
            all_violations.extend(check_directory(target))
        elif target.is_file():
            all_violations.extend(check_file(target))
        else:
            print(f"[check_router_schema_separation] 경고: {target} 없음 — 건너뜀", file=sys.stderr)

    if all_violations:
        print("[check_router_schema_separation] 위반 발견:", file=sys.stderr)
        for violation in all_violations:
            print(f"  - {violation}", file=sys.stderr)
        return 1

    print("[check_router_schema_separation] 위반 없음.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
