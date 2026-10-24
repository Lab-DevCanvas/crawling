"""배포 env 렌더링이 선택 기능 플래그와 비밀값 경계를 보존하는지 확인한다."""

import subprocess
from pathlib import Path

import pytest

from tests.unit.conftest import posix_bash, posix_shell_runs


@pytest.mark.skipif(
    not posix_shell_runs(), reason="이 환경에서는 bash로 POSIX 스크립트를 실행할 수 없다"
)
def test_explicit_optional_flags_survive_without_enabling_unspecified_defaults(tmp_path):
    template = tmp_path / "template.env"
    template.write_text(
        "REQUIRED=\n# AI_INDEX_EVENTS_ENABLED=false\n# AI_SEARCH_ENABLED=false\n"
        "# EMPTY_OPTIONAL=default\n# OMITTED_OPTIONAL=value\nINFISICAL_CLIENT_SECRET=\n"
    )
    script = Path(__file__).resolve().parents[2] / "scripts/render_deploy_env.sh"
    result = subprocess.run(
        [posix_bash(), str(script), str(template)],
        env={
            "PATH": "/usr/bin:/bin",
            "AI_INDEX_EVENTS_ENABLED": "true",
            "AI_SEARCH_ENABLED": "false",
            "EMPTY_OPTIONAL": "",
            "INFISICAL_CLIENT_SECRET": "must-not-leak",
            "UNDECLARED_SECRET": "must-not-leak-either",
        },
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.splitlines() == [
        "REQUIRED=",
        "AI_INDEX_EVENTS_ENABLED=true",
        "AI_SEARCH_ENABLED=false",
        "EMPTY_OPTIONAL=",
    ]
