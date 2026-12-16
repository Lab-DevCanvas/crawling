"""배포가 수집 서버에 준비하는 것과 고리가 찾는 것이 같은지 — 이미지, 작업 복사본, 자격증명."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from dags._config import REPO_ROOT, RepairConfig
from tests.shell import bash_path
from tests.unit.conftest import posix_bash, posix_shell_runs

PREPARE = (REPO_ROOT / "deploy" / "repair" / "prepare.sh").read_text(encoding="utf-8")
WRITERS = ("gcp_deploy.sh", "refresh_machine_env.sh")


def _declared(name: str) -> str:
    found = re.search(rf'^{name}="([^"]+)"', PREPARE, re.M)
    assert found, f"준비 스크립트에 {name}이 없다"
    return found.group(1)


def test_the_prepared_names_are_the_ones_the_loop_uses():
    config = RepairConfig.from_environment()
    assert _declared("IMAGE") == config.loop_image
    assert _declared("WORKSPACE") == config.workspace
    assert _declared("IO_DIR") == config.io_dir
    assert _declared("OWNER") == config.run_as


def test_the_deploy_prepares_the_loop():
    deploy = (REPO_ROOT / "scripts" / "gcp_deploy.sh").read_text(encoding="utf-8")
    assert "deploy/repair/prepare.sh" in deploy


@pytest.mark.parametrize("name", WRITERS)
def test_the_credentials_leave_the_shared_file_before_it_is_copied(name):
    script = (REPO_ROOT / "scripts" / name).read_text(encoding="utf-8")
    split = script.index("  $REPAIR_CREDENTIALS_REMOTE_COMMAND")
    assert split < script.index("/etc/taco/collector.env\n")


@pytest.mark.skipif(
    not posix_shell_runs(), reason="이 환경에서는 bash로 POSIX 스크립트를 실행할 수 없다"
)
def test_only_the_two_credentials_reach_the_loop(tmp_path: Path):
    home = tmp_path / "home"
    (home / "crawling").mkdir(parents=True)
    (home / "crawling" / ".env").write_text(
        "MONGODB_URI=m\nCLAUDE_CODE_OAUTH_TOKEN=c\nANTHROPIC_API_KEY=a\nGH_TOKEN=g\nMY_GH_TOKEN=x\n",
        encoding="utf-8",
        newline="\n",
    )
    script = tmp_path / "split.sh"
    script.write_text(
        f"""set -euo pipefail
# `sudo install`이 쓰는 자리를 임시 폴더로 바꾼다.
sudo() {{
  if [ "$2" = "-d" ]; then return 0; fi
  for last in "$@"; do from="${{to:-}}"; to="$last"; done
  cp "$from" "$HOME/repair.env"
}}
source "{bash_path(REPO_ROOT / "scripts" / "gcp_vm_ready.sh")}"
eval "$REPAIR_CREDENTIALS_REMOTE_COMMAND"
""",
        encoding="utf-8",
        newline="\n",
    )
    done = subprocess.run(
        [posix_bash(), bash_path(script)],
        env={"PATH": "/usr/bin:/bin", "HOME": bash_path(home)},
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    assert (home / "repair.env").read_text(encoding="utf-8").splitlines() == [
        "CLAUDE_CODE_OAUTH_TOKEN=c",
        "GH_TOKEN=g",
    ]
    assert (home / "crawling" / ".env").read_text(encoding="utf-8").splitlines() == [
        "MONGODB_URI=m",
        "ANTHROPIC_API_KEY=a",
        "MY_GH_TOKEN=x",
    ]
