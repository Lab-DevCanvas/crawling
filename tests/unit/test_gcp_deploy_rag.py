"""원격 배포 셸의 정상 기동 후 정리와 실패 시 롤백·정리 차단을 검증한다."""

import subprocess
from pathlib import Path

import pytest

from tests.shell import bash_path, tool_directory
from tests.unit.conftest import posix_bash, posix_shell_runs

pytestmark = pytest.mark.skipif(not posix_shell_runs(), reason="POSIX shell required")
SCRIPT = Path(__file__).resolve().parents[2] / "scripts/gcp_deploy_rag.sh"


@pytest.mark.parametrize(
    ("healthy", "worker_state"),
    [
        # 정상: api가 멀쩡하고 상시 워커는 **없다** — 색인은 수집 회차에 매달린 DAG가 깨운다.
        (True, ""),
        # api가 멀쩡해도 **워커가 남아 있으면 되돌린다.** 둘이 같은 큐를 보면 저장소 잠금이
        # 뒤쪽을 거절해 DAG 회차가 매번 "종료 코드 1"로 끝나고, 그 사유는 원인을 가리키지
        # 않는다 — 고칠 곳은 코드가 아니라 기계 상태인데 화면은 코드를 가리킨다.
        (True, "running"),
        # 멈춘 채 남아 있는 것도 막는다 — `start` 한 번으로 아무 커밋 없이 배타가 깨진다.
        (True, "exited"),
        (False, ""),
    ],
)
@pytest.mark.parametrize("schema_ready", [True, False])
@pytest.mark.parametrize("db_ready", [True, False])
def test_remote_deployment_health_controls_cleanup(
    tmp_path, healthy, worker_state, schema_ready, db_ready
):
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
            'if [ "${0##*/}" = curl ]; then exit "$HEALTH_EXIT"; fi\n'
            'case "$*" in *--wait-timeout*) cat >/dev/null; exit "$DB_EXIT";; esac\n'
            'case "$*" in *--prepare-only*) cat >/dev/null; exit "$SCHEMA_EXIT";; esac\n'
            # 워커 조회에 답한다. **기본은 "그런 컨테이너가 없다"** — 배포가 방금 내렸으므로
            # 그것이 정상이다. 시험이 `WORKER_STATE`로 남아 있는 경우를 만든다.
            'if [ "${0##*/}" = docker ] && [ "$1" = inspect ] && [ "$2" = -f ]; then\n'
            '  if [ -n "${WORKER_STATE:-}" ]; then printf "%s\\n" "$WORKER_STATE"; else exit 1; fi\n'
            "fi\n",
            encoding="utf-8",
        )
        file.chmod(0o755)
    root = tmp_path / "release root"
    root.mkdir()
    (root / ".env.rag-infisical").write_text("A=1\nBUILD_REVISION=old\n", encoding="utf-8")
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
            "WORKER_STATE": worker_state,
            "SCHEMA_EXIT": "0" if schema_ready else "1",
            "DB_EXIT": "0" if db_ready else "1",
        },
    )
    env_file = (root / ".env.rag-infisical").read_text(encoding="utf-8")
    assert env_file.count("BUILD_REVISION=") == 1 and f"BUILD_REVISION={revision}" in env_file
    calls = log.read_text(encoding="utf-8")
    assert "--wait --wait-timeout 60 postgres" in calls
    if db_ready:
        assert calls.index("--wait --wait-timeout 60 postgres") < calls.index("--prepare-only")
    else:
        assert "--prepare-only" not in calls
    if not schema_ready or not db_ready:
        assert "up -d --no-deps api" not in calls
    else:
        assert calls.index("--prepare-only") < calls.index("up -d --no-deps api")
    if healthy and not worker_state and schema_ready and db_ready:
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
        # 지문 전체를 기대값으로 주면 **단계까지** 대조된다.
        ("baseline:abcdef123456", "baseline:abcdef123456", False),
        ("baseline:zzzzzzzzzzzz", "baseline:abcdef123456", True),
        # **읽지 못한 것과 다른 것은 다르다** — 읽지 못했을 때 멀쩡한 배포를 되돌리면,
        # 되돌린 쪽도 같은 이유로 읽히지 않아 아무 도움이 되지 않는다.
        ("baseline", "", False),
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
            'if [ "${0##*/}" = docker ] && [ "$1" = exec ]; then printf "%s\\\n" "$RUNNING"; fi\n'
            # 워커는 배포가 내렸으므로 **없다**.
            'if [ "${0##*/}" = docker ] && [ "$1" = inspect ] && [ "$2" = -f ]; then exit 1; fi\n',
            encoding="utf-8",
        )
        file.chmod(0o755)
    root = tmp_path / "release root"
    root.mkdir()
    (root / ".env.rag-infisical").write_text("A=1\nBUILD_REVISION=old\n", encoding="utf-8")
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

    assert f"DEPLOY_VARIANT {running or 'unknown'}" in result.stdout, (
        "무엇이 도는지 기록하지 않았다"
    )
    if rolls_back:
        assert result.returncode != 0
        assert "docker tag taco-rag-pilot:previous-release taco-rag-pilot:local" in calls
        assert "systemctl" not in calls
        # 되돌렸으면 **리비전 기록을 남기지 않는다** — 옛 이미지가 도는데 기록이 새것을
        # 가리키면, 다음 사람이 무엇이 도는지 파일만 보고 틀리게 읽는다.
        assert not (root / "deployed-revision").exists()
    else:
        assert result.returncode == 0, result.stderr
        assert "previous-release taco-rag-pilot:local" not in calls
        assert (root / "deployed-revision").exists()


# ---------------------------------------------------------------------------
# 관문이 **배선돼 있는가**
#
# 스크립트가 기대 조합을 판정할 수 있어도, 워크플로가 그 값을 넘기지 않으면 그 판정은 한 번도
# 발동할 수 없다. 처음 지었을 때가 정확히 그 상태였다 — 저장소 전체에서 그 이름이 스크립트와
# 문서에만 있었고, 워크플로에서 지워도 아무 시험도 깨지지 않았다.
# ---------------------------------------------------------------------------
WORKFLOW = SCRIPT.parents[1] / ".github/workflows/deploy-gcp.yml"


def _rag_deploy_step() -> str:
    """RAG 배포 단계의 본문만 떼어낸다."""
    text = WORKFLOW.read_text(encoding="utf-8")
    start = text.index("- name: 같은 커밋을 검색 기계에 배포하고 남아 있는 상시 색인 워커를 내린다")
    rest = text[start:]
    end = rest.index("\n      - name:", 1)
    return rest[:end]


@pytest.mark.parametrize("name", ["EXPECTED_SEARCH_VARIANT", "RAG_ENV_FROM_INFISICAL"])
def test_the_rag_deploy_step_passes_the_gate_values(name):
    step = _rag_deploy_step()

    assert name in step, f"{name}을 넘기지 않으면 그 관문은 발동할 수 없다"


def test_the_values_come_from_the_secret_store_step():
    """그 값을 만드는 단계가 **먼저** 와야 한다 — 뒤면 언제나 빈 값이다."""
    text = WORKFLOW.read_text(encoding="utf-8")

    assert text.index("export_infisical_env.py") < text.index(
        "- name: 같은 커밋을 검색 기계에 배포하고 남아 있는 상시 색인 워커를 내린다"
    )
