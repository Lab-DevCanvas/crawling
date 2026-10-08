"""
`scripts/checks/router_rules.py`(CLI 진입점: `scripts/check_router_schema_separation.py`) 자체 테스트.

역할/범위: docs/layer-responsibilities.md의 하드 규칙을 강제하는 정적 분석 검사기가 규칙마다
(1) 위반 픽스처를 실제로 잡아내는지, (2) 규칙을 지킨 코드에는 오탐을 내지 않는지를 검증한다.
규칙 집합(`RULES`) 전체에 대해 실제 `src/api/routers/`에 위반이 없다는 것도 함께
확인한다 — 이 테스트가 깨지면 CI도 같이 깨진다.
"""

from pathlib import Path
from textwrap import dedent

import pytest

from scripts.check_router_schema_separation import check_directory, check_file
from scripts.checks.router_rules import _RULE_IMPLEMENTATIONS, RULES

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "tests" / "fixtures"


# ---------------------------------------------------------------------------
# 규칙: inline_model — 라우터 파일에 pydantic 모델 인라인 정의 금지
# ---------------------------------------------------------------------------
def test_detects_inline_basemodel_in_bad_fixture():
    fixture = FIXTURES / "bad_router_inline_model.py"
    # 규칙을 명시한다 — 이 픽스처는 핸들러 안에서 응답 모델도 직접 만들기 때문에, 기본 규칙 집합
    # 으로 검사하면 response_construction 위반까지 함께 잡힌다(다른 규칙별 테스트와 같은 방식).
    violations = check_file(fixture, rules=("inline_model",))

    assert len(violations) == 1
    assert "InlineDefinedResponse" in violations[0]
    assert str(fixture) in violations[0]


def test_clean_router_file_has_no_violations(tmp_path):
    clean_router = tmp_path / "clean_router.py"
    clean_router.write_text(
        "from fastapi import APIRouter\n"
        "from src.api.schemas.activity import ActivityRead\n\n"
        "router = APIRouter()\n\n"
        "@router.get('/x')\n"
        "def get_x() -> ActivityRead:\n"
        "    ...\n",
        encoding="utf-8",
    )

    assert check_file(clean_router, rules=("inline_model",)) == []


# ---------------------------------------------------------------------------
# 규칙: response_construction — 핸들러 본문에서 응답 모델 직접 생성 금지
# ---------------------------------------------------------------------------
def test_detects_response_model_construction_in_handler():
    fixture = FIXTURES / "bad_router_response_construction.py"
    violations = check_file(fixture, rules=("response_construction",))

    assert len(violations) == 1, violations
    assert "get_summary" in violations[0]
    assert "MetricsSummaryResponse" in violations[0]


def test_detects_construction_bypasses():
    """점 표기와 생성 메서드로 우회한 형태 — 둘 다 예전에 검사기를 빠져나갔다.

    호출 대상의 마지막 식별자만 보던 탓이다. 점 표기는 모듈 이름 뒤의 타입을 못 보고, 생성
    메서드는 마지막 식별자가 메서드 이름이라 응답 모델 접미사와 맞지 않았다.
    """
    fixture = FIXTURES / "bad_router_construction_bypass.py"
    violations = check_file(fixture, rules=("response_construction",))

    assert len(violations) == 2, violations
    assert any("dotted" in v for v in violations)
    assert any("validated" in v for v in violations)


def test_rules_apply_inside_package_init_files():
    """라우터를 폴더로 묶고 `__init__.py`에 두면 규칙이 통째로 꺼져 있었다.

    검사기가 파일 이름만 보고 건너뛰었기 때문이다 — 그 위 주석이 막겠다고 적은 구멍을 그 한 줄이
    다시 열고 있었다.
    """
    violations = check_directory(FIXTURES / "bad_router_package", rules=("http_exception",))

    assert len(violations) == 1, violations
    assert "__init__.py" in violations[0]


def test_response_construction_outside_handler_is_allowed(tmp_path):
    """헬퍼 함수나 모듈 레벨에서의 생성은 이 규칙의 대상이 아니다(오탐 방지)."""
    router_file = tmp_path / "router.py"
    router_file.write_text(
        "from fastapi import APIRouter\n"
        "from src.api.presenters.activity_presenter import to_list_response\n"
        "from src.api.schemas.activity import ActivityListResponse\n\n"
        "router = APIRouter()\n\n"
        "def _fallback() -> ActivityListResponse:\n"
        "    return ActivityListResponse(total=0, items=[])\n\n"
        "@router.get('/x')\n"
        "def list_x() -> ActivityListResponse:\n"
        "    return to_list_response([], total=0)\n",
        encoding="utf-8",
    )

    assert check_file(router_file, rules=("response_construction",)) == []


# ---------------------------------------------------------------------------
# 규칙: responses_doc — 라우터 안에서 `responses=` 문서화 dict 정의 금지
# ---------------------------------------------------------------------------
def test_detects_inline_responses_documentation():
    fixture = FIXTURES / "bad_router_inline_responses.py"
    violations = check_file(fixture, rules=("responses_doc",))

    messages = " | ".join(violations)
    assert len(violations) == 2, violations
    assert "_NOT_FOUND_RESPONSE" in messages  # 모듈 상수로 정의한 경우
    assert "responses=" in messages  # 데코레이터에 dict 리터럴을 바로 넘긴 경우


def test_responses_doc_imported_or_merged_is_allowed(tmp_path):
    """`src/api/responses/`에서 import한 상수를 쓰거나 `{**A, **B}`로 합치는 것은 허용된다."""
    router_file = tmp_path / "router.py"
    router_file.write_text(
        "from fastapi import APIRouter\n"
        "from src.api.responses.activities import NOT_FOUND_RESPONSE, NOT_MERGED_RESPONSE\n\n"
        "router = APIRouter()\n\n"
        "@router.get('/x', responses=NOT_FOUND_RESPONSE)\n"
        "def get_x() -> dict:\n"
        "    return {}\n\n"
        "@router.get('/y', responses={**NOT_FOUND_RESPONSE, **NOT_MERGED_RESPONSE})\n"
        "def get_y() -> dict:\n"
        "    return {}\n",
        encoding="utf-8",
    )

    assert check_file(router_file, rules=("responses_doc",)) == []


# ---------------------------------------------------------------------------
# 규칙: http_exception — 라우터 안에서 `raise HTTPException` 금지
# ---------------------------------------------------------------------------
def test_detects_raise_http_exception():
    fixture = FIXTURES / "bad_router_http_exception.py"
    violations = check_file(fixture, rules=("http_exception",))

    assert len(violations) == 1, violations
    assert "HTTPException" in violations[0]


def test_raising_domain_error_is_allowed(tmp_path):
    router_file = tmp_path / "router.py"
    router_file.write_text(
        "from fastapi import APIRouter\n"
        "from src.api.errors import ActivityNotFoundError\n\n"
        "router = APIRouter()\n\n"
        "@router.get('/x')\n"
        "def get_x() -> dict:\n"
        "    raise ActivityNotFoundError('없음')\n",
        encoding="utf-8",
    )

    assert check_file(router_file, rules=("http_exception",)) == []


# ---------------------------------------------------------------------------
# 규칙: typed_response — 타입 없는 반환/`response_model=` 누락 금지
# ---------------------------------------------------------------------------
def test_detects_untyped_response_violations():
    fixture = FIXTURES / "bad_router_untyped_response.py"
    violations = check_file(fixture, rules=("typed_response",))

    messages = " | ".join(violations)
    assert len(violations) == 4, violations
    assert "get_untyped_dict" in messages  # `-> dict`
    assert "get_untyped_dict_subscript" in messages  # `-> dict[str, Any]`
    assert "반환 타입 애너테이션이 없음" in messages  # 애너테이션 자체가 없는 경우
    assert "response_model" in messages  # 데코레이터에 response_model= 누락


def test_typed_response_allows_named_model_and_none(tmp_path):
    """named 모델 + `response_model=` 조합과, 본문이 없는 204 핸들러(`-> None`)는 허용된다."""
    router_file = tmp_path / "router.py"
    router_file.write_text(
        dedent(
            """
            from fastapi import APIRouter
            from src.api.schemas.activity import ActivityRead

            router = APIRouter()

            @router.get('/x', response_model=ActivityRead)
            def get_x() -> ActivityRead:
                ...

            @router.delete('/x', status_code=204)
            def delete_x() -> None:
                ...
            """
        ),
        encoding="utf-8",
    )

    assert check_file(router_file, rules=("typed_response",)) == []


def test_typed_response_ignores_non_handler_functions(tmp_path):
    """라우트 데코레이터가 없는 헬퍼 함수는 이 규칙의 대상이 아니다(오탐 방지)."""
    router_file = tmp_path / "router.py"
    router_file.write_text(
        dedent(
            """
            from fastapi import APIRouter

            router = APIRouter()

            def _helper() -> dict:
                return {}
            """
        ),
        encoding="utf-8",
    )

    assert check_file(router_file, rules=("typed_response",)) == []


# ---------------------------------------------------------------------------
# 실제 라우터 — 규칙 전체에 위반이 없어야 한다
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("rule", RULES)
def test_real_routers_directory_has_no_violations(rule):
    routers_dir = REPO_ROOT / "src" / "api" / "routers"
    violations = check_directory(routers_dir, rules=(rule,))

    assert violations == [], f"src/api/routers/*.py가 `{rule}` 규칙을 위반한다: " + "; ".join(
        violations
    )


def test_check_directory_recurses_into_subfolders(tmp_path):
    """라우터를 하위 폴더로 묶어도 규칙이 꺼지지 않는다 — 폴더가 검사 구멍이 되면 안 된다."""
    nested = tmp_path / "admin"
    nested.mkdir()
    (nested / "audit.py").write_text(
        dedent(
            """
            from fastapi import APIRouter, HTTPException

            router = APIRouter()

            @router.get("/audit")
            def read_audit() -> dict:
                raise HTTPException(status_code=404)
            """
        ),
        encoding="utf-8",
    )

    violations = check_directory(tmp_path)

    messages = " | ".join(violations)
    assert "admin" in messages, violations
    assert "HTTPException" in messages
    assert "read_audit" in messages


def test_package_init_files_are_checked_too(tmp_path):
    """하위 폴더의 `__init__.py`도 평평한 파일과 **똑같이 검사한다.**

    예전에는 건너뛰었고 이 테스트가 그 동작을 고정하고 있었다. 패키지 표시용 빈 파일을 염두에 둔
    편의였는데, 그 때문에 라우터를 폴더로 묶고 `__init__.py`에 두면 **규칙 다섯 개가 전부 꺼졌다**
    — 흔한 구성이다. 빈 표시 파일은 검사해도 걸릴 것이 없으므로 따로 빼지 않는다.
    """
    nested = tmp_path / "admin"
    nested.mkdir()
    (nested / "__init__.py").write_text(
        "from pydantic import BaseModel\n\n\nclass Leaked(BaseModel):\n    pass\n",
        encoding="utf-8",
    )

    violations = check_directory(tmp_path)

    assert len(violations) == 1, violations
    assert "__init__.py" in violations[0]
    assert "Leaked" in violations[0]


def test_empty_package_marker_is_not_a_violation(tmp_path):
    """빈 표시 파일에서 오탐이 나면 패키지 구성 자체를 못 쓰게 된다."""
    nested = tmp_path / "admin"
    nested.mkdir()
    (nested / "__init__.py").write_text("", encoding="utf-8")

    assert check_directory(tmp_path) == []


def test_rule_set_is_single_and_complete():
    """규칙 집합은 하나뿐이다 — 구현된 규칙과 실행되는 규칙이 어긋날 여지를 두지 않는다."""
    assert tuple(_RULE_IMPLEMENTATIONS) == RULES
