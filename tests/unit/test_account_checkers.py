"""
계정 계열 검사기 둘의 판정을 고정한다 — 프로필 최소수집과 토큰 추출 단일 지점.

검사기가 **아무것도 걸러내지 못하는 상태**로 초록불이 되는 것을 막는 것이 이 테스트의 목적이다.
그 상태는 가장 알아채기 어렵다: CI는 통과하고 보고는 "위반 없음"이며, 규칙이 꺼진 사실은 누군가
실제로 금지된 코드를 넣어 보기 전까지 드러나지 않는다. 실제로 이 검사기를 쓰는 중에 그 일이 한 번
있었다(마이그레이션을 훑는다고 적어 뒀는데 그 파일들은 열 이름을 생 SQL 문자열로 적어, 한 건도
걸러내지 못했다).

그래서 판정을 **양방향으로** 본다 — 금지된 모양을 넣으면 걸리고, 정당한 모양은 걸리지 않는다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.checks.profile_minimization import (
    FRAGMENTS_NAME,
    FRAGMENTS_SOURCE,
    FragmentsUnavailable,
    forbidden_fragments,
)
from scripts.checks.profile_minimization import (
    check_file as check_profile_file,
)
from scripts.checks.profile_minimization import (
    check_repo as check_profile_repo,
)
from scripts.checks.token_transport import (
    DEFAULT_ROOTS as TRANSPORT_ROOTS,
)
from scripts.checks.token_transport import (
    EXEMPT as TRANSPORT_EXEMPT,
)
from scripts.checks.token_transport import (
    check_file as check_transport_file,
)
from scripts.checks.token_transport import (
    check_repo as check_transport_repo,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _write(tmp_path: Path, name: str, source: str) -> Path:
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# 프로필 최소수집 — 금지 목록 읽기
# ---------------------------------------------------------------------------
def test_the_forbidden_list_is_read_from_its_single_source():
    """목록을 검사기에 베껴 적지 않는다 — 두 벌이 되면 어긋난다."""
    fragments = forbidden_fragments(REPO_ROOT)

    assert "resident" in fragments
    assert "bank" in fragments


def test_a_missing_list_fails_instead_of_passing_quietly(tmp_path):
    """목록을 못 읽었을 때 "위반 없음"으로 끝내면, 이름이 바뀐 순간 이 검사가 아무것도 검사하지
    않는 상태로 영원히 초록불이 된다."""
    source = tmp_path / FRAGMENTS_SOURCE
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("RENAMED: tuple[str, ...] = ('resident',)\n", encoding="utf-8")

    with pytest.raises(FragmentsUnavailable, match=FRAGMENTS_NAME):
        forbidden_fragments(tmp_path)


def test_an_absent_source_file_fails(tmp_path):
    with pytest.raises(FragmentsUnavailable):
        forbidden_fragments(tmp_path)


def test_an_empty_list_fails(tmp_path):
    """비어 있는 목록은 모든 이름을 통과시킨다 — 그것을 정상으로 보면 안 된다."""
    source = tmp_path / FRAGMENTS_SOURCE
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(f"{FRAGMENTS_NAME}: tuple[str, ...] = ()\n", encoding="utf-8")

    with pytest.raises(FragmentsUnavailable):
        forbidden_fragments(tmp_path)


# ---------------------------------------------------------------------------
# 프로필 최소수집 — 판정
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "declaration",
    [
        "    birth_date: str | None = None",
        "    phone_number: str = ''",
        "    bank_account: str | None = None",
        "    user_resident_number_2: str = ''",
        "    passport_no: str = ''",
    ],
    ids=["birth", "phone", "bank", "renamed", "passport"],
)
def test_a_forbidden_declaration_is_reported(tmp_path, declaration):
    """부분 일치로 본다 — 완전 일치로만 보면 이름을 조금 바꿔 빠져나간다."""
    path = _write(tmp_path, "models.py", f"class Facts:\n{declaration}\n")

    violations = check_profile_file(
        path, display="models.py", fragments=("birth", "phone", "bank", "resident", "passport")
    )

    assert len(violations) == 1
    assert "받지 않는 값" in violations[0]


def test_allowed_declarations_are_not_reported(tmp_path):
    """오탐이 나면 프로필을 선언할 수 없다."""
    path = _write(
        tmp_path,
        "models.py",
        "class Facts:\n"
        "    age_band: str | None = None\n"
        "    residence_regions: list[str] = []\n"
        "    education_stage: str | None = None\n"
        "    income_band: str | None = None\n",
    )

    assert check_profile_file(path, display="models.py", fragments=("birth", "phone")) == []


def test_a_module_level_declaration_is_also_seen(tmp_path):
    """열 묶음을 모듈 상수로 빼 두는 모양이 있다 — 클래스 본문만 보면 그 자리가 빈다."""
    path = _write(tmp_path, "tables.py", "phone_number = column()\n")

    assert check_profile_file(path, display="tables.py", fragments=("phone",)) != []


def test_a_syntax_error_is_reported_not_swallowed(tmp_path):
    """읽을 수 없는 파일을 조용히 넘기면 그 파일만 검사 밖에 남는다."""
    path = _write(tmp_path, "broken.py", "class Facts(:\n")

    violations = check_profile_file(path, display="broken.py", fragments=("phone",))

    assert violations and "파싱 실패" in violations[0]


def test_the_real_repository_is_clean():
    assert check_profile_repo(REPO_ROOT) == []


# ---------------------------------------------------------------------------
# 토큰 추출 단일 지점
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "source",
    [
        'value = request.headers.get("Authorization")',
        'value = request.headers.get("cookie")',
        "value = request.headers.get(name)",
        'value = request.cookies.get("theme")',
        "value = request.headers",
        "value = req.headers[0]",
    ],
    ids=["get", "raw-cookie-header", "computed-name", "cookie", "attribute", "subscript"],
)
def test_reading_request_headers_is_reported(tmp_path, source):
    path = _write(tmp_path, "router.py", f"def handler(request):\n    {source}\n")

    violations = check_transport_file(path, display="router.py")

    assert any("직접 읽는다" in one for one in violations)


def test_reading_a_header_that_cannot_hold_a_token_is_not_reported(tmp_path):
    path = _write(
        tmp_path,
        "router.py",
        'def handler(request):\n    x = request.headers.get("content-type")\n',
    )

    assert check_transport_file(path, display="router.py") == []


def test_writing_response_headers_is_not_reported(tmp_path):
    """응답에 값을 **싣는** 것은 다른 일이고, 실제로 상관관계 ID를 그렇게 넣는다."""
    path = _write(
        tmp_path, "handler.py", 'def make(response):\n    response.headers["X-Id"] = "1"\n'
    )

    assert check_transport_file(path, display="handler.py") == []


def test_using_the_header_name_is_reported(tmp_path):
    """이름을 아는 자리도 하나여야 한다 — 바꿀 때 한쪽이 남는다."""
    path = _write(tmp_path, "router.py", 'NAME = "Authorization"\n')

    violations = check_transport_file(path, display="router.py")

    assert violations and "이름을 직접 쓴다" in violations[0]


def test_the_header_name_is_matched_regardless_of_case(tmp_path):
    """규격이 대소문자를 구분하지 않으므로 소문자로 적어 우회할 수 있어서는 안 된다."""
    path = _write(tmp_path, "router.py", 'NAME = "authorization"\n')

    assert check_transport_file(path, display="router.py") != []


def test_mentioning_the_header_in_a_docstring_is_allowed(tmp_path):
    """설계 근거를 적는 글에서 헤더 이름을 언급하지 못하게 하면 그 이유를 적을 자리가 사라진다."""
    path = _write(
        tmp_path,
        "router.py",
        '"""Authorization 헤더로만 받는 이유를 적는다."""\n\n\n'
        'def handler():\n    """Authorization 헤더는 Access 토큰 자리다."""\n    return 1\n',
    )

    assert check_transport_file(path, display="router.py") == []


def test_the_extraction_point_itself_is_exempt():
    """규칙이 가리키는 바로 그 한 자리다 — 유예가 아니라 규칙의 정의다."""
    assert "src/api/auth/transport.py" in TRANSPORT_EXEMPT


def test_the_exempt_file_actually_exists():
    """옮겨지거나 지워진 경로가 면제 목록에 남으면, 그 규칙은 아무 자리도 지키지 않는다."""
    for relative in TRANSPORT_EXEMPT:
        assert (REPO_ROOT / relative).exists(), relative


def test_the_checked_roots_actually_exist():
    for relative in TRANSPORT_ROOTS:
        assert (REPO_ROOT / relative).exists(), relative


def test_the_real_api_layer_is_clean():
    assert check_transport_repo(REPO_ROOT) == []


def test_a_syntax_error_in_the_api_layer_is_reported(tmp_path):
    """읽을 수 없는 파일을 조용히 넘기면 그 파일만 검사 밖에 남는다 — 가장 알아채기 어려운 구멍이다."""
    path = _write(tmp_path, "broken.py", "def handler(request:\n")

    violations = check_transport_file(path, display="broken.py")

    assert violations and "파싱 실패" in violations[0]


def test_using_a_token_cookie_name_is_reported(tmp_path):
    """쿠키 이름을 아는 자리도 하나여야 한다.

    토큰이 헤더로만 오던 때에는 헤더 이름만 보면 됐다. 쿠키로도 오게 되면서, 쿠키 이름을 보지
    않으면 **규칙이 절반만 남는다** — 다른 파일이 그 이름으로 직접 꺼내도 통과한다.
    """
    path = _write(tmp_path, "router.py", 'NAME = "taco_access"\n')

    violations = check_transport_file(path, display="router.py")

    assert violations and "이름을 직접 쓴다" in violations[0]


def test_reading_request_cookies_is_reported(tmp_path):
    """쿠키도 전송 수단이다 — 보지 않으면 그 경로로 인증을 흉내낼 수 있다."""
    path = _write(tmp_path, "router.py", 'def f(request):\n    return request.cookies.get("x")\n')

    violations = check_transport_file(path, display="router.py")

    assert violations and "request.cookies" in violations[0]
