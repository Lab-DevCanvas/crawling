"""
"임포트는 항상 절대 경로로 쓴다(상대 임포트 금지)"는 규칙이 실제로 강제되는지 검증한다.

역할/범위: 규칙 자체는 `pyproject.toml`의 ruff `TID252`(`ban-relative-imports = "all"`)가 lint로
강제한다. 이 테스트는 그 설정이 켜져 있고 위반을 정말로 잡는지, 그리고 저장소에 위반이 없는지를
고정한다 — 설정이 조용히 빠지면 `python -m ruff check .`는 여전히 통과하므로, 그 상태를 알아챌
장치가 필요하다.
"""

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG = REPO_ROOT / "pyproject.toml"


def _ruff(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--config", str(CONFIG), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=REPO_ROOT,
    )


def test_relative_import_is_rejected(tmp_path):
    """형제 모듈을 가리키는 `.`도, 상위를 가리키는 `..`도 모두 위반이다."""
    module = tmp_path / "module.py"
    module.write_text(
        'from .sibling import thing\nfrom ..parent import other\n\n__all__ = ["other", "thing"]\n',
        encoding="utf-8",
    )

    result = _ruff("--select", "TID252", str(module))

    assert result.returncode != 0, result.stdout
    assert result.stdout.count("TID252") == 2, result.stdout


def test_absolute_import_is_accepted(tmp_path):
    module = tmp_path / "module.py"
    module.write_text(
        'from src.shared.errors.base import AppError\n\n__all__ = ["AppError"]\n',
        encoding="utf-8",
    )

    result = _ruff("--select", "TID252", str(module))

    assert result.returncode == 0, result.stdout


def test_repository_has_no_relative_imports():
    result = _ruff("--select", "TID252", ".")

    assert result.returncode == 0, result.stdout
