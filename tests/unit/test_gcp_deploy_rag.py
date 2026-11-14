"""원격 배포 셸의 정상 기동 후 정리와 실패 시 롤백·정리 차단을 검증한다."""

import subprocess
from pathlib import Path

import pytest

from tests.shell import bash_path, tool_directory
from tests.unit.conftest import posix_bash, posix_shell_runs

pytestmark = pytest.mark.skipif(not posix_shell_runs(), reason="POSIX shell required")
SCRIPT = Path(__file__).resolve().parents[2] / "scripts/gcp_deploy_rag.sh"


@pytest.mark.parametrize("healthy", [True, False])
def test_remote_deployment_health_controls_cleanup(tmp_path, healthy):
    payload = (
        SCRIPT.read_text(encoding="utf-8")
        .split("<<'RAG_DEPLOY'\n", 1)[1]
        .rsplit("\nRAG_DEPLOY", 1)[0]
    )
    # 서버 전용 잠금 위치만 임시 디렉토리로 바꾼다. 배포 명령의 나머지는 그대로 실행한다.
    # 잠금 경로를 **그 셸이 열 수 있는 꼴**로 넘긴다. Windows 경로(`C:\...`)를 그대로 주면
    # 셸이 그것을 경로로 읽지 못해, 그 글자들을 이름으로 가진 파일을 **지금 디렉터리에
    # 만든다** — 실제로 그렇게 저장소 뿌리에 쓰레기 파일이 쌓였고 커밋까지 됐다.
    payload = payload.replace("/run/taco-rag-maintenance.lock", bash_path(tmp_path / "lock"))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for command in ["docker", "curl", "install", "systemctl", "flock", "sleep", "tar", "rm", "cp"]:
        file = bin_dir / command
        file.write_text(
            '#!/usr/bin/env bash\nprintf "%s %s\\n" "${0##*/}" "$*" >> "$CALL_LOG"\n'
            'if [ "${0##*/}" = curl ]; then exit "$HEALTH_EXIT"; fi\n',
            encoding="utf-8",
        )
        file.chmod(0o755)
    root = tmp_path / "release root"
    root.mkdir()
    revision = "a" * 40
    log = tmp_path / "calls"
    result = subprocess.run(
        [posix_bash(), "-s", "--", str(root), revision],
        input=payload,
        text=True,
        # 인코딩을 **고정한다.** 비우면 플랫폼 로케일로 쓰려다 원격 스크립트의 한국어에서
        # 깨지고, 그 실패는 배포 스크립트의 결함처럼 보인다(리눅스에서는 드러나지 않는다).
        encoding="utf-8",
        capture_output=True,
        env={
            # 대역 폴더를 그 bash가 쓸 수 있는 꼴로 바꾸고, POSIX 기본 경로에 없는
            # 도구(`git`)의 자리를 더한다 — 좁힌 PATH에서 정당한 도구까지 사라지면
            # 그 실패를 스크립트의 결함으로 읽게 된다.
            "PATH": f"{bash_path(bin_dir)}:{tool_directory('git')}:/usr/bin:/bin",
            "CALL_LOG": str(log),
            "HEALTH_EXIT": "0" if healthy else "1",
        },
    )
    calls = log.read_text(encoding="utf-8")
    if healthy:
        assert result.returncode == 0, result.stderr
        assert (root / "deployed-revision").read_text(encoding="utf-8") == revision + "\n"
        assert calls.index("curl ") < calls.index("systemctl enable")
        assert calls.index("flock -u 9") < calls.index("systemctl start taco-rag-cleanup.service")
    else:
        assert result.returncode != 0
        assert "docker tag taco-rag-pilot:previous-release taco-rag-pilot:local" in calls
        assert "systemctl" not in calls
        assert not (root / "deployed-revision").exists()


@pytest.mark.parametrize(
    ("expected", "running", "rolls_back"),
    [
        ("baseline", "baseline:abcdef123456", False),
        ("baseline", "decision-binary:abcdef123456", True),
        ("", "decision-binary:abcdef123456", False),
    ],
)
def test_the_running_variant_is_recorded_and_can_refuse_the_deploy(
    tmp_path, expected, running, rolls_back
):
    """리비전이 같아도 **조합이 다를 수 있다.**

    조합 이름은 이미지가 아니라 그 기계의 설정 파일에서 온다. 그래서 "배포가 끝났다"는 것이
    "기대한 조합이 돈다"를 뜻하지 않는다 — 지문을 받아 기록하고, 기대값이 주어졌을 때만
    판정한다(기대를 추측해 되돌리면 멀쩡한 배포를 깨뜨린다).
    """
    payload = (
        SCRIPT.read_text(encoding="utf-8")
        .split("<<'RAG_DEPLOY'\n", 1)[1]
        .rsplit("\nRAG_DEPLOY", 1)[0]
    )
    payload = payload.replace("/run/taco-rag-maintenance.lock", bash_path(tmp_path / "lock"))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for command in ["docker", "curl", "install", "systemctl", "flock", "sleep", "tar", "rm", "cp"]:
        file = bin_dir / command
        # `docker exec ... python -c ...`만 지문을 돌려주고, 나머지 호출은 기록만 한다.
        file.write_text(
            '#!/usr/bin/env bash\nprintf "%s %s\\\n" "${0##*/}" "$*" >> "$CALL_LOG"\n'
            'if [ "${0##*/}" = docker ] && [ "$1" = exec ]; then printf "%s\\\n" "$RUNNING"; fi\n',
            encoding="utf-8",
        )
        file.chmod(0o755)
    root = tmp_path / "release root"
    root.mkdir()
    log = tmp_path / "calls"
    result = subprocess.run(
        [posix_bash(), "-s", "--", str(root), "a" * 40, expected],
        input=payload,
        text=True,
        encoding="utf-8",
        capture_output=True,
        env={
            "PATH": f"{bash_path(bin_dir)}:{tool_directory('git')}:/usr/bin:/bin",
            "CALL_LOG": str(log),
            "HEALTH_EXIT": "0",
            "RUNNING": running,
        },
    )
    calls = log.read_text(encoding="utf-8")

    assert f"DEPLOY_VARIANT {running}" in result.stdout, "무엇이 도는지 기록하지 않았다"
    if rolls_back:
        assert result.returncode != 0
        assert "docker tag taco-rag-pilot:previous-release taco-rag-pilot:local" in calls
        assert "systemctl" not in calls
    else:
        assert result.returncode == 0, result.stderr
        assert "previous-release taco-rag-pilot:local" not in calls
