"""배포 env 렌더링이 선택 기능 플래그와 비밀값 경계를 보존하는지 확인한다."""

import subprocess
from pathlib import Path

import pytest


def _posix_shell_runs() -> bool:
    """`bash`로 POSIX 셸 스크립트를 실제로 돌릴 수 있는 환경인가.

    검사 대상이 아니라 **환경**을 본다. Windows에서는 `bash`가 WSL의 것으로 잡혀 Windows 경로의
    스크립트를 열지 못하는 일이 있고(`execvpe(/bin/bash) failed`), 그러면 렌더러가 멀쩡해도 이
    테스트만 빨간불이 된다 — 그 빨간불이 상주하면 사람이 전체 결과를 읽지 않게 된다.

    단언을 느슨하게 하지 않고 **돌릴 수 없는 환경에서만** 건너뛴다. 배포가 도는 CI는 POSIX라
    거기서는 항상 실행된다.
    """
    try:
        probe = subprocess.run(["bash", "-c", "printf ok"], capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return probe.returncode == 0 and probe.stdout.strip() == b"ok"


@pytest.mark.skipif(
    not _posix_shell_runs(), reason="이 환경에서는 bash로 POSIX 스크립트를 실행할 수 없다"
)
def test_explicit_optional_flags_survive_without_enabling_unspecified_defaults(tmp_path):
    template = tmp_path / "template.env"
    template.write_text(
        "REQUIRED=\n# AI_INDEX_EVENTS_ENABLED=false\n# AI_SEARCH_ENABLED=false\n"
        "# EMPTY_OPTIONAL=default\n# OMITTED_OPTIONAL=value\nINFISICAL_CLIENT_SECRET=\n"
    )
    script = Path(__file__).resolve().parents[2] / "scripts/render_deploy_env.sh"
    result = subprocess.run(
        ["bash", str(script), str(template)],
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
