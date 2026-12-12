"""
`scripts/checks/env_access.py`(CLI 진입점: `scripts/check_env_access.py`) 자체 테스트.

역할/범위: "설정은 `Settings` 단일 진입점으로만 읽는다"는 규칙을 강제하는 검사기가 위반
픽스처를 잡아내고, 환경변수를 `get_settings()`로 읽는 정상 코드에는 오탐을 내지 않는지 검증한다.
"저장소 전체에 위반 0건" 자체는 여기가 아니라 CI 스텝(`.github/workflows/ci.yml`의
`python scripts/check_env_access.py`)과 pre-commit 훅이 강제한다 — 검사 범위(`DEFAULT_ROOTS`)를
한 곳에서만 정의하기 위해서다.
"""

from pathlib import Path

from scripts.checks.env_access import (
    DEFAULT_ROOTS,
    EXEMPT,
    check_file,
    check_repo,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
BAD_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "bad_env_access.py"


def test_detects_every_direct_access_form_in_bad_fixture():
    """픽스처가 담은 세 가지 접근 형태(`os.environ`, `os.getenv`, `from os import getenv`)를 모두 잡는다."""
    violations = check_file(BAD_FIXTURE)

    messages = " | ".join(violations)
    assert len(violations) == 3, violations
    for fragment in ("os.environ", "os.getenv", "from os import getenv"):
        assert fragment in messages, (fragment, messages)


def test_settings_entry_point_usage_is_not_flagged(tmp_path):
    """`get_settings()`로 읽는 정상 코드와, `os`의 다른 기능은 위반이 아니다."""
    clean = tmp_path / "clean.py"
    clean.write_text(
        "import os\n"
        "from src.shared.config import get_settings\n"
        "\n"
        "settings = get_settings()\n"
        "uri = settings.mongodb_uri\n"
        "name = os.path.basename(__file__)\n"
        "sep = os.sep\n",
        encoding="utf-8",
    )

    assert check_file(clean) == []


def test_writing_the_process_environment_is_not_a_read(tmp_path):
    """값을 **넣는** 코드는 이 규칙이 막는 구멍을 만들지 않는다.

    규칙이 막는 것은 "목록 밖의 키가 읽힌다"는 것이다. 넣는 키는 `Settings`가 읽어야 쓸모가
    있으므로 결국 목록 안에 있다. 자기 프로세스를 직접 띄우는 프로그램에는 그것이 서버에
    설정을 주는 **유일한 통로**이고, 거기서 막으면 그 프로그램이 존재할 수 없다.
    """
    writer = tmp_path / "rehearse_something.py"
    writer.write_text(
        "import os\n"
        "\n"
        "\n"
        "def configure():\n"
        '    os.environ["JWT_SECRET"] = "x"\n'
        '    os.environ.update({"OPERATOR_EMAILS": "a@b.c"})\n'
        '    del os.environ["JWT_SECRET"]\n',
        encoding="utf-8",
    )

    assert check_file(writer) == []


def test_writing_from_a_collected_test_is_still_a_violation(tmp_path):
    """수집되는 파일에서는 격리 없는 변경이 **다른 테스트로 새어 나간다** — 그쪽은 막는다."""
    collected = tmp_path / "test_leaky.py"
    collected.write_text(
        'import os\n\n\ndef test_something():\n    os.environ["JWT_SECRET"] = "x"\n',
        encoding="utf-8",
    )

    violations = check_file(collected)

    assert len(violations) == 1, violations
    assert "monkeypatch.setenv()" in violations[0]


def test_reading_is_a_violation_even_in_a_program(tmp_path):
    """읽기는 어디서든 위반이다 — 쓰기를 풀어 준 것이 읽기까지 풀어 주지 않는다."""
    reader = tmp_path / "rehearse_reading.py"
    reader.write_text(
        'import os\n\n\ndef configure():\n    return os.environ["JWT_SECRET"]\n',
        encoding="utf-8",
    )

    violations = check_file(reader)

    assert len(violations) == 1, violations
    assert "get_settings()" in violations[0]


def test_docstring_mention_is_not_a_violation(tmp_path):
    """문자열로만 `os.environ`을 언급하는 docstring·주석은 위반이 아니다(코드가 아니라 설명이다)."""
    mention = tmp_path / "mention.py"
    mention.write_text(
        '"""다른 모듈은 os.environ을 직접 읽지 않고 get_settings()로 가져온다."""\n'
        "# os.getenv 대신 Settings를 쓴다.\n"
        'KEY = "os.environ"\n',
        encoding="utf-8",
    )

    assert check_file(mention) == []


def test_settings_module_itself_is_the_single_entry_point():
    """규칙이 지목하는 단일 진입점은 규칙의 정의상 대상이 아니다 — 어딘가 한 곳은 환경을 읽어야 한다."""
    assert "src/shared/config/settings.py" in EXEMPT


def test_default_roots_cover_the_python_code():
    """검사 범위가 조용히 좁아지지 않게 — 저장소의 파이썬 코드 전부가 들어 있어야 한다."""
    for root in ("src", "scripts", "tests"):
        assert root in DEFAULT_ROOTS, root


def test_bad_fixture_is_exempt_from_repository_scan():
    """픽스처는 위반 코드를 담고 있어야 하므로 저장소 전체 스캔에서는 제외된다."""
    assert "tests/fixtures/bad_env_access.py" in EXEMPT

    violations = check_repo(REPO_ROOT, roots=("tests",))

    assert violations == []


def test_aliased_os_import_is_caught(tmp_path: Path):
    """`import os as _o` 한 줄로 검사가 꺼지고 있었다 — 이름을 `"os"`로 고정했기 때문이다."""
    target = tmp_path / "sneaky.py"
    target.write_text('import os as _o\n\nX = _o.environ.get("ZZ")\n', encoding="utf-8")

    violations = check_file(target)

    assert len(violations) == 1, violations
    assert "environ" in violations[0]


def test_unrelated_module_named_like_os_is_not_flagged(tmp_path: Path):
    """별칭을 추적하면서 오탐이 늘면 안 된다 — 다른 모듈의 같은 이름 속성은 대상이 아니다."""
    target = tmp_path / "fine.py"
    target.write_text('import mylib as _o\n\nX = _o.environ.get("ZZ")\n', encoding="utf-8")

    assert check_file(target) == []


def test_migration_environment_is_in_scope():
    """마이그레이션 실행 환경은 접속 문자열을 다루는 가장 전형적인 자리인데 범위 밖이었다.

    그 파일 자신이 "이 저장소는 `Settings` 밖 읽기를 검사기로 막는다"고 적으면서 정작 그 검사를
    받지 않고 있었다.
    """
    assert "migrations" in DEFAULT_ROOTS


def test_dotenv_at_module_scope_is_caught(tmp_path: Path):
    """불러오기만 해도 프로세스 환경이 바뀌는 모양 — 그 변경은 되돌려지지 않는다.

    실제로 이 모양 때문에 수집 신뢰성 시험이 `scripts/run_collectors.py`를 불러오면서 운영
    `.env`를 프로세스에 올렸고, 뒤에 도는 시험이 자기가 세우지 않은 자격증명을 보고 실패했다.
    """
    target = tmp_path / "entrypoint.py"
    target.write_text(
        "from dotenv import load_dotenv\n\nload_dotenv('.env')\n\n\ndef main():\n    return 0\n",
        encoding="utf-8",
    )

    violations = check_file(target)

    assert len(violations) == 1, violations
    assert "load_dotenv" in violations[0]


def test_dotenv_inside_a_function_is_allowed(tmp_path: Path):
    """규칙이 막는 것은 *언제* 올리는가다 — 실행할 때 올리는 것은 이 프로그램이 할 일이다."""
    target = tmp_path / "entrypoint.py"
    target.write_text(
        "from dotenv import load_dotenv\n\n\ndef main():\n    load_dotenv('.env')\n    return 0\n",
        encoding="utf-8",
    )

    assert check_file(target) == []


def test_dotenv_through_the_module_name_is_also_caught(tmp_path: Path):
    """호출을 이름 한 조각으로 보지 않으면 `import dotenv` 한 줄로 규칙이 꺼진다."""
    target = tmp_path / "entrypoint.py"
    target.write_text("import dotenv\n\ndotenv.load_dotenv('.env')\n", encoding="utf-8")

    assert len(check_file(target)) == 1


class TestWhatCountsAsAConfigurationKey:
    """이 규칙은 **저장소가 정의하는 설정 키**를 다룬다.

    실행 호스트가 자기 사실을 알리려고 넣는 변수는 값을 정하는 쪽이 저장소가 아니므로
    `Settings` 필드도 `.env.example` 줄도 만들 수 없다 — 그래서 대상이 아니다.
    """

    def test_reading_a_host_fact_by_name_is_not_a_violation(self, tmp_path):
        source = tmp_path / "bootstrap.py"
        source.write_text(
            "import os\n"
            "\n"
            "def in_actions():\n"
            '    return os.environ.get("GITHUB_ACTIONS") == "true"\n'
            "\n"
            "def in_ci():\n"
            '    return bool(os.environ["CI"])\n',
            encoding="utf-8",
        )
        assert check_file(source, display="bootstrap.py") == []

    def test_a_repository_key_is_still_a_violation(self, tmp_path):
        source = tmp_path / "leaky.py"
        source.write_text(
            'import os\n\ndef uri():\n    return os.environ["MONGODB_URI"]\n',
            encoding="utf-8",
        )
        assert check_file(source, display="leaky.py"), "저장소 설정 키인데 통과했다"

    def test_a_key_passed_as_a_variable_is_still_a_violation(self, tmp_path):
        """무엇을 읽는지 알 수 없으면 봐주지 않는다 — 이름을 상수로 적은 읽기만 해당한다."""
        source = tmp_path / "dynamic.py"
        source.write_text(
            "import os\n\ndef anything(name):\n    return os.environ.get(name)\n",
            encoding="utf-8",
        )
        assert check_file(source, display="dynamic.py"), "변수 키인데 통과했다"
