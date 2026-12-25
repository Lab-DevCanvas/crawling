"""`scripts/export_infisical_env.py`의 종료 코드·출력 순서 계약 테스트.

역할/범위: 로그인·조회(네트워크)와 값의 모양(마스킹·환경 파일 형식)은 `scripts/infisical.py`의
몫이라 여기서는 대체한다(그쪽 검증은 tests/unit/test_infisical.py). 이 파일이 고정하는 것은
**배포 워크플로가 이 스크립트의 종료 코드와 출력 순서에 의존하는 부분**이다.

왜 그게 계약인가:
- 자격증명이 없을 때 실패하면 Infisical을 쓰지 않는 실행(포크 PR 등)에서 CI 전체가 막힌다.
- 환경 이름을 잘못 줘서 받은 비밀값이 0개인데 0으로 끝나면, 배포는 성공하고 그 값을 쓰는 기능만
  조용히 꺼진다 — 이 스크립트를 둔 이유 자체가 그 침묵을 깨는 것이다.
- 마스킹 지시는 값을 내보내기 **전에** 나가야 한다. 순서가 뒤집히면 그 사이에 찍힌 값이 공개
  로그에 그대로 남는다.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from scripts.infisical import InfisicalError
from src.shared.config import Settings

CRAWLING_ROOT = Path(__file__).resolve().parents[2]

SECRETS = {"MONGODB_URI": "mongodb://host", "ANTHROPIC_API_KEY": "sk-secret"}


def _load_module():
    """`scripts/`는 패키지가 아니라 파일 경로로 직접 로드한다(scripts/checks/만 패키지다)."""
    path = CRAWLING_ROOT / "scripts" / "export_infisical_env.py"
    spec = importlib.util.spec_from_file_location("export_infisical_env_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _with_credentials(module, monkeypatch, *, secrets=None, error: str | None = None):
    """자격증명이 **있는** 상태로 만든다. 부분 구현 더블이 아니라 실제 `Settings`를 쓴다."""
    settings = Settings(
        _env_file=None,
        infisical_project_id="proj",
        infisical_client_id="client",
        infisical_client_secret="secret",
    )
    monkeypatch.setattr(module, "get_settings", lambda: settings)
    monkeypatch.setattr(module, "login", lambda credentials: "token")

    def _fetch(token, project_id, environment):
        if error is not None:
            raise InfisicalError(error)
        return dict(secrets or {})

    monkeypatch.setattr(module, "fetch_secrets", _fetch)


@pytest.fixture
def cli():
    return _load_module()


def test_without_credentials_it_skips_instead_of_failing(cli, monkeypatch, capsys):
    """실패로 만들면 Infisical을 쓰지 않는 실행에서 CI 전체가 막힌다."""
    # 개발 기계의 `.env`를 먼저 읽은 시험이 있으면 자격증명이 환경에 남아 있다.
    for name in ("INFISICAL_CLIENT_ID", "INFISICAL_CLIENT_SECRET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(cli, "get_settings", lambda: Settings(_env_file=None))
    monkeypatch.setattr(
        cli, "login", lambda credentials: pytest.fail("자격증명이 없으면 로그인하면 안 된다")
    )

    assert cli.main(["--environment", "prod"]) == 0
    assert "건너뛴다" in capsys.readouterr().out


def test_environment_is_required(cli):
    """환경 이름을 생략하면 argparse가 2로 끝낸다 — 기본값을 두면 엉뚱한 환경을 내보낸다."""
    with pytest.raises(SystemExit) as exit_info:
        cli.main([])

    assert exit_info.value.code == 2


def test_lookup_failure_returns_one_with_the_reason_on_stderr(cli, monkeypatch, capsys):
    _with_credentials(cli, monkeypatch, error="usage limit 소진")

    assert cli.main(["--environment", "prod"]) == 1
    assert "usage limit 소진" in capsys.readouterr().err


def test_empty_environment_is_a_failure_not_a_silent_success(cli, monkeypatch, capsys):
    """0으로 끝내면 값 없이 배포가 성공하고, 그 값을 쓰는 기능만 조용히 꺼진다."""
    _with_credentials(cli, monkeypatch, secrets={})

    assert cli.main(["--environment", "typo"]) == 1
    assert "typo" in capsys.readouterr().err


def test_mask_directives_come_before_the_key_names_are_printed(cli, monkeypatch, capsys):
    """순서가 뒤집히면 그 사이에 찍힌 값이 공개 로그에 그대로 남는다."""
    _with_credentials(cli, monkeypatch, secrets=SECRETS)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")

    assert cli.main(["--environment", "prod"]) == 0
    out = capsys.readouterr().out

    assert out.index("::add-mask::") < out.index("2개 내보냈다")
    for value in SECRETS.values():
        assert f"::add-mask::{value}" in out


def test_no_value_is_printed_when_this_is_not_github_actions(cli, monkeypatch, capsys):
    """Actions 밖에서는 **값이 한 글자도** 나오지 않는다 — 키 이름만이다.

    `::add-mask::<값>`은 Actions에게만 지시이고, 사람의 터미널에서는 값을 찍는 줄이다.
    확인하려고 손으로 돌리는 것이 비밀값을 기록으로 내보내는 길이어서는 안 된다.
    """
    _with_credentials(cli, monkeypatch, secrets=SECRETS)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)

    assert cli.main(["--environment", "prod"]) == 0
    out = capsys.readouterr().out

    assert "::add-mask::" not in out
    for value in SECRETS.values():
        assert value not in out, "값이 찍혔다"
    for key in SECRETS:
        assert key in out, "키 이름은 보여야 한다"


def test_env_file_receives_the_values_only_when_asked(cli, monkeypatch, tmp_path, capsys):
    """경로를 생략하면 키 이름만 보여준다 — 값을 내보내는 것은 명시적으로 요청했을 때만이다."""
    _with_credentials(cli, monkeypatch, secrets=SECRETS)
    env_file = tmp_path / "github_env"

    assert cli.main(["--environment", "prod"]) == 0
    assert not env_file.exists()

    assert cli.main(["--environment", "prod", "--env-file", str(env_file)]) == 0
    written = env_file.read_text(encoding="utf-8")
    capsys.readouterr()

    # 값 안의 줄바꿈이 뒤를 망가뜨리지 않는 구분자 형식이어야 한다(scripts/infisical.py).
    assert "MONGODB_URI<<__MONGODB_URI_EOF__" in written
    assert "mongodb://host" in written
    assert written.endswith("\n")


def test_env_file_is_appended_not_overwritten(cli, monkeypatch, tmp_path, capsys):
    """워크플로가 넘기는 파일은 이미 다른 단계가 쓴 값을 담고 있다 — 덮어쓰면 그것이 사라진다."""
    _with_credentials(cli, monkeypatch, secrets=SECRETS)
    env_file = tmp_path / "github_env"
    env_file.write_text("EXISTING=1\n", encoding="utf-8")

    assert cli.main(["--environment", "prod", "--env-file", str(env_file)]) == 0
    capsys.readouterr()

    assert env_file.read_text(encoding="utf-8").startswith("EXISTING=1\n")
