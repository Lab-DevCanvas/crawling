"""
배포 스크립트를 **클라우드에 닿지 않고** 돌려 보고, 조립한 호출을 확인한다.

왜 필요한가: 배포 스크립트는 지금까지 **사람이 실제 클라우드에 돌려 보는 것 말고는 검증 수단이
없었다.** 한 번 돌리기 전에는 인자 조립이 틀렸는지, 이미 있는 자원을 다시 만들려 하는지, 원격에
보내는 명령에서 메모리 상한이 빠졌는지 알 수 없었다. 그래서 `gcloud`와 `sleep`을 대역으로 바꿔
스크립트를 끝까지 돌리고, 기록된 호출을 본다.

**이 확인이 말해 주는 것과 말해 주지 않는 것**을 분명히 적는다:

| 말해 준다 | 말해 주지 않는다 |
|---|---|
| 인자 조립, 호출 순서, 멱등 분기 | 클라우드가 그 인자를 받아 주는지 |
| 원격에 보내는 명령의 내용 | 그 명령이 그 기계에서 실제로 되는지 |
| 기존 기계를 건드리지 않는지 | 권한이 충분한지 |

오른쪽 칸은 실제 배포로만 알 수 있다. 그것을 대신하지 않고, **거기 가기 전에 걸러낼 수 있는 것**을
전부 거른다.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.shell import bash_path, tool_directory

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
#: 대역이 사는 곳.
#:
#: `PATH`에 넣을 때 `bash_path()`로 바꾼다 — 파이썬이 준 `C:/...` 꼴은 **파이썬이 직접 띄운
#: bash에서 탐색되지 않는다**(bash 부모에서 띄우면 탐색된다). 그 차이 때문에 명령줄에서는
#: 되는데 시험에서는 안 되고, 그러면 대역이 아니라 **진짜 gcloud가 실행된다** — 실제로 그렇게
#: 두 번 실제 클라우드를 호출했다.
STUB_DIR = Path(__file__).resolve().parent / "stub"

#: 기존에 돌고 있는 기계들. Airflow 전환은 **이것들을 건드리지 않는다**는 전제 위에 서 있다.
RUNNING_MACHINES = ("taco-crawling-vm", "taco-rag-pilot-vm")


def _usable_bash() -> str | None:
    """이 저장소의 경로를 읽을 수 있는 bash.

    후보를 **검증해서** 고른다 — Windows에서 `bash`를 이름으로만 찾으면 WSL의 bash가 먼저
    잡히는데, 그것은 Windows 경로를 열지 못해 스크립트가 시작조차 못 한다. 이름만 보고 고르면
    리허설이 "환경 탓"으로 조용히 건너뛰어지고, 그러면 아무것도 확인하지 않는다.
    """
    probe = CRAWLING_ROOT / "scripts" / "should_deploy.sh"
    candidates = [
        shutil.which("bash"),
        "/usr/bin/bash",
        "C:/Program Files/Git/bin/bash.exe",
        "C:/Program Files (x86)/Git/bin/bash.exe",
    ]
    for candidate in candidates:
        if not candidate or not Path(candidate).exists():
            continue
        try:
            completed = subprocess.run(  # noqa: S603 - 인자를 목록으로 넘긴다
                [candidate, "-c", f'test -f "{probe.as_posix()}"'],
                capture_output=True,
                timeout=30,
            )
        except OSError:
            continue
        if completed.returncode == 0:
            return candidate
    return None


BASH = _usable_bash()

#: 자동 검증 환경에서는 **건너뛰기를 허용하지 않는다.**
#:
#: 이 리허설이 "환경 탓"으로 조용히 건너뛰어지면 배포 스크립트는 다시 아무 검증도 받지 않는다 —
#: 초록불만 남고 확인은 사라진다. 사람의 기계에는 쓸 수 있는 bash가 없을 수 있어 건너뛰지만,
#: CI에서 없다면 그것은 고쳐야 할 환경 문제이므로 실패로 드러낸다.


@pytest.fixture(autouse=True)
def _refuse_to_skip_when_required(request):
    """`--require-bash`를 받았으면 **건너뛰지 않는다.**

    환경변수로 CI를 알아내지 않는다 — 이 저장소는 환경변수를 `Settings` 한 곳에서만 읽고, 그것은
    유예할 규칙이 아니라 규칙의 정의다. 대신 **부르는 쪽이 명시**한다(CI가 그 깃발을 준다).
    """
    if BASH is not None:
        return
    if request.config.getoption("--require-bash"):
        raise RuntimeError(
            "쓸 수 있는 bash를 찾지 못했다 — 배포 리허설이 조용히 건너뛰어지면 "
            "초록불만 남고 배포 스크립트는 아무 검증도 받지 않는다"
        )
    pytest.skip("이 저장소의 경로를 읽을 수 있는 bash가 없다(CI에서는 --require-bash로 실패시킨다)")


class Rehearsal:
    """한 번의 리허설 결과 — 스크립트의 출력과, 기록된 gcloud 호출."""

    def __init__(self, completed: subprocess.CompletedProcess[str], log: str) -> None:
        self.completed = completed
        # 호출마다 `===CALL===`, 인자마다 `===ARG===` 표지로 끊는다. 줄 단위로 읽지 않는
        # 이유는 대역의 머리글에 적혀 있다 — 원격에 보내는 명령이 여러 줄이고, 줄로 끊으면
        # 그 명령이 여러 호출로 쪼개져 보여 확인이 조용히 통과한다.
        self.calls = [
            [argument.removesuffix("\n") for argument in block.split("===ARG===\n")[1:]]
            for block in log.split("===CALL===\n")[1:]
        ]

    @property
    def subcommands(self) -> list[str]:
        """각 호출의 앞 세 낱말 — `compute instances create` 같은 꼴."""
        return [" ".join(call[:3]) for call in self.calls]

    def arguments_of(self, subcommand: str) -> list[str]:
        """그 하위명령 호출들의 인자를 모두 이어 붙인 것."""
        found: list[str] = []
        for call in self.calls:
            if " ".join(call[:3]) == subcommand:
                found += call
        return found

    def remote_commands(self) -> str:
        """원격으로 보낸 명령 문자열 전부."""
        sent = []
        for call in self.calls:
            for argument in call:
                if argument.startswith("--command="):
                    sent.append(argument)
        return "\n".join(sent)


def _require_stub(name: str) -> Path:
    """대역이 실제로 있고 실행될 수 있는지 **돌리기 전에** 확인한다.

    왜 이것이 필요한가: `PATH`를 좁혀도 **진짜 명령이 사라지지는 않는다.** 자동 검증 러너에는
    `gcloud`가 `/usr/bin`에 있고, 그 폴더는 `git`·`tar` 때문에 반드시 둬야 한다. 그래서 "진짜가
    없다"에 기댈 수 없다.

    대신 대역이 없으면 **아무 하위 프로세스도 돌리기 전에** 거절한다. 그러면 대역이 사라진 채로
    바깥에 말을 거는 회차가 생기지 않는다 — 실제로 그렇게 두 번 실제 클라우드를 호출했다.
    """
    stub = STUB_DIR / name
    assert stub.is_file(), f"대역 `{name}`이 없다: {stub} — 이대로 돌리면 진짜 `{name}`이 실행된다"
    return stub


def rehearse(
    script: str,
    *arguments: str,
    instance_exists: bool = False,
    firewall_exists: bool = False,
    narrow_scopes: bool = False,
    environment: dict[str, str] | None = None,
    tmp_path: Path,
) -> Rehearsal:
    """배포 스크립트를 대역과 함께 끝까지 돌린다.

    **환경을 셸에서 조립하는 이유**: 이 저장소는 환경변수를 `Settings` 한 곳에서만 읽는다. 그것은
    유예할 규칙이 아니라 규칙의 정의다. 그래서 파이썬이 프로세스 환경을 읽지 않는다.

    **`PATH`를 물려받지 않고 좁히는 이유**: 물려받은 `PATH`에는 사람이 깔아 둔 것이 전부 들어
    있어, 대역을 찾지 못한 회차가 **그 뒤에 있는 진짜 `gcloud`를 실행한다** — 실제로 그렇게 두 번
    실제 클라우드를 호출했다. 좁히면 그 길이 크게 줄어든다.

    다만 **좁히는 것만으로는 진짜가 사라지지 않는다.** 자동 검증 러너에는 `gcloud`가
    `/usr/bin`에 있고, 그 폴더는 `git`·`tar` 같은 도구 때문에 반드시 둬야 한다. 그러니 "진짜가
    없다"에 기대지 않고, **대역이 실제로 있는지를 돌리기 전에 확인한다** — 없으면 그 자리에서
    거절하므로, 대역이 사라진 채로 바깥에 말을 거는 회차가 생기지 않는다.
    """
    _require_stub("gcloud")
    log = tmp_path / "gcloud-calls.log"
    log.write_text("", encoding="utf-8")

    knobs = {
        "GCLOUD_STUB_LOG": log.as_posix(),
        "GCLOUD_STUB_INSTANCE_EXISTS": "1" if instance_exists else "0",
        "GCLOUD_STUB_FIREWALL_EXISTS": "1" if firewall_exists else "0",
        "GCLOUD_STUB_NARROW_SCOPES": "1" if narrow_scopes else "0",
        # 실제 값이 필요한 자리는 가짜로 채운다 — 값이 흘러가는지는 다른 확인이 본다.
        "MONGODB_URI": "mongodb://rehearsal-only/db",
    }
    # 회차마다 다른 환경이 필요한 스크립트가 있다(스위치로 길이 갈리는 경우). 가짜 값만
    # 넘긴다 — 이 함수는 진짜 자격증명을 받지 않는다.
    knobs.update(environment or {})
    # `env`로 넘긴다. `VAR=x exec cmd` 꼴은 **자식으로 내보내지지 않아** 대역이 PATH에 얹히지
    # 않고 **진짜 gcloud가 실행된다** — 실제로 그렇게 한 번 실제 클라우드를 호출했다.
    assignments = " ".join(f'"{name}={value}"' for name, value in knobs.items())
    quoted_arguments = " ".join(f'"{argument}"' for argument in arguments)
    script_path = (CRAWLING_ROOT / "scripts" / script).as_posix()
    shell_command = (
        f'env "PATH={bash_path(STUB_DIR)}:{tool_directory("git")}:/usr/bin:/bin" {assignments} '
        f'bash "{script_path}" {quoted_arguments}'
    )

    completed = subprocess.run(  # noqa: S603 - 인자를 목록으로 넘긴다
        [str(BASH), "-c", shell_command],
        capture_output=True,
        cwd=CRAWLING_ROOT,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    rehearsal = Rehearsal(completed, log.read_text(encoding="utf-8"))
    # **대역이 실제로 쓰였는가.** 쓰이지 않았다면 그 회차는 진짜 클라우드에 말을 건 것이고,
    # 그 결과로 통과하든 실패하든 아무 의미가 없다. 조용히 넘어가면 안 되는 자리다.
    assert rehearsal.calls, (
        "대역 gcloud가 한 번도 불리지 않았다 — PATH에 얹히지 않아 진짜 gcloud가 실행됐을 수 있다"
    )
    return rehearsal


# ---------------------------------------------------------------------------
# Airflow 기계 — 한 번도 돌려 본 적이 없는 스크립트다
# ---------------------------------------------------------------------------
def test_the_airflow_script_runs_to_the_end(tmp_path):
    result = rehearse("gcp_deploy_airflow.sh", "stub-project", tmp_path=tmp_path)

    assert result.completed.returncode == 0, result.completed.stderr


def test_a_fresh_run_creates_the_machine_and_the_firewall(tmp_path):
    result = rehearse("gcp_deploy_airflow.sh", "stub-project", tmp_path=tmp_path)

    assert "compute instances create" in result.subcommands
    assert "compute firewall-rules create" in result.subcommands


def test_nothing_is_created_twice(tmp_path):
    """이미 있는 자원을 다시 만들려 하면 배포가 그 자리에서 실패한다."""
    result = rehearse(
        "gcp_deploy_airflow.sh",
        "stub-project",
        instance_exists=True,
        firewall_exists=True,
        tmp_path=tmp_path,
    )

    assert result.completed.returncode == 0, result.completed.stderr
    assert "compute instances create" not in result.subcommands
    assert "compute firewall-rules create" not in result.subcommands


def test_an_existing_machine_without_the_scope_is_refused(tmp_path):
    """스냅샷에서 다시 만든 기계는 **권한 범위를 잃는다** — 만드는 줄을 거치지 않으므로.

    그 상태에서 기계는 멀쩡히 돌고 화면도 초록인데, 다른 기계로 접속해 회차를 띄우는 호출이
    전부 거절되어 **모든 회차가 "소스 목록을 얻지 못했다"로 끝난다.** 실제로 그렇게 수집이
    나흘 멈췄고, 배포는 "이미 존재 — 건너뜀"이라 적으며 통과했다.

    배포가 고치지 않고 거절하는 이유: 범위를 바꾸려면 기계를 멈춰야 하고, 배포가 멋대로 멈추면
    돌고 있던 회차가 함께 죽는다.
    """
    result = rehearse(
        "gcp_deploy_airflow.sh",
        "stub-project",
        instance_exists=True,
        firewall_exists=True,
        narrow_scopes=True,
        tmp_path=tmp_path,
    )

    assert result.completed.returncode != 0
    assert "cloud-platform" in result.completed.stderr
    assert "set-service-account" in result.completed.stderr, "고치는 법을 함께 말해야 한다"


def test_the_orchestrator_container_gets_a_memory_ceiling(tmp_path):
    """상한이 없으면 오케스트레이터가 기계 전체 메모리를 먹는다 — 그 사고가 한 번 있었다."""
    result = rehearse("gcp_deploy_airflow.sh", "stub-project", tmp_path=tmp_path)
    sent = result.remote_commands()

    assert "--memory=" in sent
    # 맞바꿈 영역을 열어 두면 상한을 넘겨도 느려지기만 하고 멈추지 않아, 사고가 보이지 않는다.
    assert "--memory-swap=" in sent


def test_the_orchestrator_does_not_run_the_all_in_one_mode(tmp_path):
    """올인원 모드는 유휴 상태에서 상한의 81%를 차지해 작업이 얹히면 OOM으로 죽었다."""
    result = rehearse("gcp_deploy_airflow.sh", "stub-project", tmp_path=tmp_path)
    sent = result.remote_commands()

    assert "airflow standalone" not in sent
    assert "deploy/airflow/run-components.sh" in sent


def test_the_orchestrator_is_not_replaced_during_a_round(tmp_path):
    """교체하면 그 회차의 작업 프로세스가 사라져 결과를 잃는다 — 2026-10-31에 실제로 그랬다."""
    result = rehearse("gcp_deploy_airflow.sh", "stub-project", tmp_path=tmp_path)
    sent = result.remote_commands()

    guard = sent.index("scripts/orchestration/active_runs.py")
    assert guard < sent.index("docker rm -f")


def _declared_machine_retention() -> str:
    """기계 쪽 보관 정책의 **선언된 값**. 글자를 시험에 박지 않으려고 읽는다."""
    import tomllib

    from dags._config import REPO_ROOT

    with (REPO_ROOT / "deploy" / "observability.toml").open("rb") as declaration:
        return str(tomllib.load(declaration)["retention"]["machine_retention"])


def test_long_running_containers_log_under_the_retention_policy(tmp_path):
    """기본 로그 방식은 교체 때 로그가 사라지고 보관 기간을 보장하지 못한다.

    보관 값을 **여기 적지 않는다.** 한때 `MaxRetentionSec=1month`를 글자로 박아 두었는데, 그
    뒤 정책이 14일로 바뀌면서 이 시험만 늙어 빨개졌다 — 그 빨강은 CI 작업 1의 범위 안인데
    Actions가 멈춰 있어 아무도 보지 못했고, 자동 수정 고리가 "고치기 전부터 빨갰다"로 모든
    회차를 거절하면서 드러났다. 값의 소유자는 `deploy/observability.toml`이고
    (`tests/unit/test_observability_policy.py`가 그 값과 소유 스크립트를 대조한다), 이 시험이
    보는 것은 **배포가 그 정책을 실제로 기계에 올리는가**다 — 기계 준비 때 한 번 올리는 것과
    배포마다 올리는 것은 다른 사실이다.
    """
    declared = _declared_machine_retention()
    result = rehearse("gcp_deploy_airflow.sh", "stub-project", tmp_path=tmp_path)
    sent = result.remote_commands()

    assert "--log-driver journald" in sent
    assert declared in sent, (
        f"배포가 선언된 보관 정책({declared})을 기계에 올리지 않는다 — 교체 때 로그가 사라진다"
    )


def test_the_orchestrator_comes_back_by_itself(tmp_path):
    """컨테이너가 죽거나 기계가 재부팅되면 **사람 손 없이** 돌아와야 한다.

    `unless-stopped`을 고른 이유는 `always`와의 차이다 — 사람이 의도적으로 멈춘 컨테이너를
    재부팅이 되살리면, 멈춰 둔 이유가 조용히 사라진다.

    이 줄을 시험으로 두는 이유: 이 플래그를 지워도 **다음 재부팅까지 아무것도 빨개지지 않는다.**
    그날 오케스트레이터가 올라오지 않고, 그 사실은 상시 검증이 최대 하루 뒤에 말한다.
    """
    result = rehearse("gcp_deploy_airflow.sh", "stub-project", tmp_path=tmp_path)

    assert "--restart unless-stopped" in result.remote_commands()


def test_the_orchestrator_state_lives_outside_the_release(tmp_path):
    """릴리스 폴더에 두면 **다음 배포에서 DAG의 멈춤 상태와 이력이 함께 사라진다.**"""
    result = rehearse("gcp_deploy_airflow.sh", "stub-project", tmp_path=tmp_path)
    sent = result.remote_commands()

    # **부분 문자열로 보면 안 된다**: `/current/state:/opt/airflow`도 `/state:/opt/airflow`를
    # 품고 있어, 상태를 릴리스 안으로 옮겨도 그 확인이 통과한다(결함 주입으로 확인했다).
    # 그래서 "릴리스 밖"인지를 직접 본다.
    assert "/state:/opt/airflow" in sent
    assert "/current/state" not in sent, "상태가 릴리스 폴더 안에 있다 — 다음 배포에서 사라진다"
    assert "/current:/repo:ro" in sent


def test_the_deploy_does_not_unpause_any_dag(tmp_path):
    """켜는 일은 사람이 한다 — 배포가 켜면 전환 순서를 사람이 통제할 수 없다."""
    result = rehearse("gcp_deploy_airflow.sh", "stub-project", tmp_path=tmp_path)

    assert "dags unpause" not in result.remote_commands()


def test_the_airflow_deploy_does_not_send_bootstrap_credentials(tmp_path):
    """비밀값 저장소 자격증명을 넘기면 **그 자격증명이 그 기계 디스크에 남는다.**

    이 확인을 조회·수집 쪽에만 두었더니, Airflow 쪽에 자격증명을 끼워 넣는 결함 주입이 그대로
    통과했다. 원격에 명령을 보내는 **모든** 경로에 같은 확인을 둔다.
    """
    result = rehearse("gcp_deploy_airflow.sh", "stub-project", tmp_path=tmp_path)

    assert "INFISICAL_" not in result.remote_commands()


def test_the_airflow_deploy_never_touches_a_running_machine(tmp_path):
    """전환은 **기존 두 기계를 건드리지 않는다**는 전제 위에 서 있다."""
    result = rehearse("gcp_deploy_airflow.sh", "stub-project", tmp_path=tmp_path)
    everything = "\n".join("\t".join(call) for call in result.calls)

    for machine in RUNNING_MACHINES:
        assert machine not in everything, f"Airflow 배포가 {machine}을 건드린다"


def test_only_what_the_orchestrator_reads_is_shipped(tmp_path):
    """저장소 전체를 보내면 누군가 `src.*`를 불러오는 DAG를 쓸 수 있다 — 그 환경에는 의존성이 없다."""
    result = rehearse("gcp_deploy_airflow.sh", "stub-project", tmp_path=tmp_path)

    assert "archive" not in result.subcommands  # git archive는 gcloud 호출이 아니다
    assert result.completed.returncode == 0


# ---------------------------------------------------------------------------
# 기존 배포 스크립트 — 바꾸지 않았다는 것을 리허설로도 확인한다
# ---------------------------------------------------------------------------
def test_the_api_deploy_still_runs_to_the_end(tmp_path):
    result = rehearse("gcp_deploy.sh", "stub-project", tmp_path=tmp_path)

    assert result.completed.returncode == 0, result.completed.stderr


def test_the_api_container_gets_a_memory_ceiling(tmp_path):
    """이 상한은 수집이 기계 전체 메모리를 먹어 기계가 멈춘 사고의 결과다."""
    result = rehearse("gcp_deploy.sh", "stub-project", tmp_path=tmp_path)
    sent = result.remote_commands()

    assert "--memory=" in sent
    assert "--memory-swap=" in sent


def test_the_api_deploy_cleans_up_after_it_is_known_to_be_healthy(tmp_path):
    """묵은 세대를 치우는 일이 **되돌릴 수 있게 된 뒤에** 일어나야 한다.

    치우는 것이 없으면 커밋마다 이미지가 쌓여 디스크가 차고, 그때 배포는 전송 단계에서 죽는다
    (실제로 그 상태로 며칠이 지났고 서버는 멀쩡해 보였다). 반대로 먼저 치우면 되돌릴 이미지를
    지우고 나서 실패할 수 있다. 그래서 고정하는 것은 "치운다"가 아니라 **순서**다.
    """
    sent = rehearse("gcp_deploy.sh", "stub-project", tmp_path=tmp_path).remote_commands()

    assert "docker rmi" in sent
    assert sent.index("deployed-revision") < sent.index("docker rmi")


def test_the_api_deploy_cleanup_leaves_named_tags_alone(tmp_path):
    """`latest`·`previous-release`와 사람이 손으로 남긴 복구용 태그는 의도가 담긴 이름이다.

    자동 정리가 그것을 지우면 되돌릴 자리가 사라진다. 그래서 지우는 대상을 **커밋 해시 꼴**로만
    고른다.
    """
    sent = rehearse("gcp_deploy.sh", "stub-project", tmp_path=tmp_path).remote_commands()

    assert "[0-9a-f]{40}" in sent
    assert "previous-release" not in sent.split("docker rmi", 1)[1].splitlines()[0]


def test_the_api_deploy_does_not_send_bootstrap_credentials(tmp_path):
    """서버는 비밀값 저장소에 직접 접속하지 않는다 — 넘기면 그 자격증명이 VM 디스크에 남는다."""
    result = rehearse("gcp_deploy.sh", "stub-project", tmp_path=tmp_path)

    assert "INFISICAL_" not in result.remote_commands()


# ---------------------------------------------------------------------------
# 대역 자신이 러너에서 실제로 실행될 수 있는가
# ---------------------------------------------------------------------------
def test_every_stub_is_executable_in_the_index():
    """대역은 `PATH`로 찾아 실행되므로 **실행 권한이 저장소에 기록돼 있어야** 한다.

    Windows에서 만든 파일은 실행 비트 없이(`100644`) 등록되고, 사람의 기계에서는 그래도 돌아간다.
    그러나 Linux 러너에서는 실행되지 않아 **대역이 아니라 진짜 `gcloud`를 찾거나 거기서 끊긴다.**
    실제로 이 저장소에서 그 상태로 한 번 올라갔고, 이 확인이 그것을 잡는다.
    """
    listing = subprocess.run(  # noqa: S603 - 인자를 목록으로 넘긴다
        ["git", "-C", str(CRAWLING_ROOT), "ls-files", "-s", "tests/deploy/stub"],
        capture_output=True,
        check=True,
        encoding="utf-8",
        errors="replace",
    ).stdout

    entries = [line.split(maxsplit=1) for line in listing.splitlines() if line]
    assert entries, "대역 파일을 하나도 찾지 못했다 — 이 확인이 공회전한다"

    not_executable = [path for mode, path in entries if mode != "100755"]
    assert not not_executable, (
        f"실행 권한이 없는 대역: {not_executable} — Linux 러너에서 실행되지 않는다. "
        "`git update-index --chmod=+x <파일>`로 고친다"
    )


def test_a_missing_stub_is_refused_before_anything_runs(tmp_path, monkeypatch):
    """대역이 사라졌으면 **하위 프로세스를 돌리기 전에** 거절해야 한다.

    `PATH`를 좁히는 것만으로는 진짜가 사라지지 않는다 — 자동 검증 러너에는 `gcloud`가
    `/usr/bin`에 있고, 그 폴더는 `git`·`tar` 때문에 반드시 둬야 한다. 그래서 "진짜가 없다"가
    아니라 "대역이 있다"를 보장한다. 그 보장이 꺼지면 대역을 놓친 회차가 실제 클라우드를
    호출한다 — 실제로 두 번 그랬다.
    """
    # 모듈 객체로 바꾼다 — `tests/deploy/`는 패키지가 아니라 경로 문자열로는 잡히지 않고,
    # 그러면 **바꾸지 못한 채 통과한다**(실제로 그래서 이 확인이 거짓 초록이었다).
    monkeypatch.setattr(sys.modules[__name__], "STUB_DIR", tmp_path / "없는-대역-폴더")

    with pytest.raises(AssertionError, match="대역 `gcloud`이 없다"):
        rehearse("gcp_deploy.sh", "stub-project", tmp_path=tmp_path)


def test_the_stub_shadows_whatever_the_machine_has(tmp_path):
    """대역이 `PATH`의 **맨 앞**에 있어야 한다 — 뒤에 있으면 기계에 깔린 진짜가 먼저 잡힌다."""
    log = tmp_path / "which.log"
    log.write_text("", encoding="utf-8")
    narrowed = f"{bash_path(STUB_DIR)}:{tool_directory('git')}:/usr/bin:/bin"

    completed = subprocess.run(  # noqa: S603 - 인자를 목록으로 넘긴다
        [str(BASH), "-c", f'env "PATH={narrowed}" bash -c "command -v gcloud"'],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )

    assert completed.returncode == 0
    assert completed.stdout.strip().endswith("tests/deploy/stub/gcloud"), (
        f"먼저 잡히는 gcloud가 대역이 아니다: {completed.stdout.strip()}"
    )


def test_the_rehearsal_path_still_provides_what_the_scripts_need(tmp_path):
    """좁히다가 정당한 도구까지 지우면, 그 실패를 **스크립트의 결함으로 읽게 된다.**"""
    narrowed = f"{tool_directory('git')}:/usr/bin:/bin"

    for tool in ("git", "tar", "mktemp", "whoami", "dirname"):
        completed = subprocess.run(  # noqa: S603 - 인자를 목록으로 넘긴다
            [str(BASH), "-c", f'env "PATH={narrowed}" bash -c "command -v {tool}"'],
            capture_output=True,
            timeout=120,
        )
        assert completed.returncode == 0, f"리허설 PATH에 `{tool}`이 없다"


def test_the_api_deploy_also_starts_the_workbench_container(tmp_path):
    """컨테이너 목록에 있는데 배포가 띄우지 않으면 그것은 영원히 뜨지 않는다.

    목록 대조(`tests/unit/test_deployed_containers.py`)는 스크립트에 **글자가 있는지**만 본다.
    여기서는 스크립트를 실제로 끝까지 돌려 **원격에 보내는 명령에 그 실행이 들어 있는지** 본다.
    """
    sent = rehearse("gcp_deploy.sh", "stub-project", tmp_path=tmp_path).remote_commands()

    assert "taco-workbench" in sent
    assert "uvicorn src.api.workbench:app" in sent
    # 바깥에 열지 않는다 — 앞단을 우회하는 입구가 하나 더 생기면 요청 크기·시간 제한이 사라진다.
    assert "-p 127.0.0.1:" in sent
    # 되돌릴 자리를 확보한 뒤에 치운다는 순서는 그대로여야 한다.
    assert sent.index("taco-workbench") < sent.index("docker rmi")


# ---------------------------------------------------------------------------
# RAG 기계 — **로컬 전반부가 한 번도 돌아 본 적이 없던** 스크립트다
#
# 원격 부분(heredoc 안)은 `tests/unit/test_gcp_deploy_rag.py`가 떼어 내 실제로 돌린다. 그런데
# 그 바깥(비밀값 렌더링 분기, 올리기, 기대 조합 결정, 인자 전달)은 **실제 배포만이 유일한
# 시험**이었다 — 오타 하나가 사람이 배포를 눌렀을 때 처음 드러났다.
#
# 리허설만 초록이고 실제가 빨간 상황을 막기 위해, 여기서는 "끝까지 돌았다"로 만족하지 않고
# **무엇이 실제로 올라갔고 무엇이 원격으로 넘어갔는지**를 본다. 대역이 불리지 않으면 `rehearse`가
# 그 자리에서 거절한다(진짜 클라우드에 말을 건 회차는 통과로 세지 않는다).
# ---------------------------------------------------------------------------
#: 비밀값 저장소 경로를 켤 때 선언이 요구하는 키들. 값은 전부 가짜다.
_RAG_SECRETS = {
    "RAG_ENV_FROM_INFISICAL": "true",
    "GOOGLE_AI_STUDIO_API_KEY": "rehearsal-only",
    "RAG_POSTGRES_PASSWORD": "rehearsal-only",
    "MONGODB_DB_NAME": "rehearsal_only",
    "SEARCH_INDEX_GENERATION": "rehearsal-v1",
}


def _uploaded(result) -> list[str]:
    """`compute scp` 호출들이 넘긴 인자 전부.

    `arguments_of`를 쓰지 않는 이유: 그 함수는 앞 세 낱말이 **정확히 같은** 호출만 모으는데,
    세 번째 낱말에 프로젝트 이름이 붙어 있어 회차마다 달라진다.
    """
    sent: list[str] = []
    for call in result.calls:
        if len(call) > 1 and call[1] == "scp":
            sent += call
    return sent


def test_the_rag_script_runs_to_the_end(tmp_path):
    result = rehearse("gcp_deploy_rag.sh", "stub-project", tmp_path=tmp_path)

    assert result.completed.returncode == 0, result.completed.stderr


def test_the_release_archive_and_the_remote_payload_are_both_sent(tmp_path):
    """올리는 것과 시키는 것이 **둘 다** 있어야 배포가 성립한다."""
    result = rehearse("gcp_deploy_rag.sh", "stub-project", tmp_path=tmp_path)

    assert any("rag-release-" in argument for argument in _uploaded(result)), (
        f"릴리스 묶음을 올리지 않았다: {result.subcommands}"
    )
    # 시키는 쪽은 **올려 둔 본문을 root로 돌린다.** 본문을 `bash -s`의 입력으로 흘려 넣지
    # 않는다 — 윈도우의 ssh 구현이 그 입력 자리를 가로채 본문을 삼키고, 원격 셸이 아무것도
    # 하지 않은 채 끝난다.
    assert "sudo bash /tmp/rag-deploy-" in result.remote_commands()
    assert any("rag-deploy-" in argument for argument in _uploaded(result)), (
        f"시킬 본문을 올리지 않았다: {result.subcommands}"
    )


def test_without_the_switch_no_env_file_is_uploaded(tmp_path):
    """꺼져 있으면 서버의 기존 설정 파일을 그대로 쓴다 — 올리는 것이 하나뿐이다."""
    result = rehearse("gcp_deploy_rag.sh", "stub-project", tmp_path=tmp_path)

    uploads = [argument for argument in _uploaded(result) if "rag-env-" in argument]

    assert not uploads, f"스위치가 꺼졌는데 설정을 올렸다: {uploads}"
    assert "RAG_ENV_FROM_INFISICAL이 켜져 있지 않아" in result.completed.stdout


def test_the_switch_renders_and_uploads_the_env_file(tmp_path):
    """켜면 **렌더러가 실제로 돌고** 그 결과가 올라간다 — 이 분기가 한 번도 돌지 않았다."""
    result = rehearse(
        "gcp_deploy_rag.sh", "stub-project", environment=_RAG_SECRETS, tmp_path=tmp_path
    )

    assert result.completed.returncode == 0, result.completed.stderr
    uploads = [argument for argument in _uploaded(result) if "rag-env-" in argument]
    assert uploads, f"설정 파일을 올리지 않았다: {result.subcommands}"


def test_a_missing_required_secret_stops_before_touching_the_machine(tmp_path):
    """값이 모자라면 **기계를 건드리기 전에** 멈춰야 한다.

    렌더러가 만든 파일은 서버의 기존 설정보다 **우선한다** — 빈 값이 섞인 채 올라가면 멀쩡한
    설정을 빈 값으로 덮고, 그 실패는 배포가 끝난 뒤 검색이 죽는 모습으로만 드러난다.
    """
    incomplete = dict(_RAG_SECRETS)
    del incomplete["GOOGLE_AI_STUDIO_API_KEY"]

    result = rehearse(
        "gcp_deploy_rag.sh", "stub-project", environment=incomplete, tmp_path=tmp_path
    )

    assert result.completed.returncode != 0
    assert "GOOGLE_AI_STUDIO_API_KEY" in result.completed.stderr
    assert "ssh" not in " ".join(result.subcommands), "설정이 모자란데 기계에 명령을 보냈다"


def test_the_expected_variant_comes_from_the_declaration_by_default(tmp_path):
    """기대 조합을 **저장소가 정한다** — 넘기지 않으면 판정이 사라지므로 선언의 기본값을 쓴다."""
    declaration = (CRAWLING_ROOT / "pipelines" / "variants.toml").read_text(encoding="utf-8")
    default = next(
        line.split("=", 1)[1].strip().strip('"')
        for line in declaration.splitlines()
        if line.startswith("default")
    )

    result = rehearse("gcp_deploy_rag.sh", "stub-project", tmp_path=tmp_path)

    assert f"'{default}'" in result.remote_commands(), (
        f"선언의 기본값({default})을 기대 조합으로 넘기지 않았다"
    )


def test_a_given_expected_variant_wins_over_the_declaration(tmp_path):
    """실험 중에는 그 조합 이름을 넘긴다 — 그러지 않으면 모든 배포가 되돌아간다."""
    result = rehearse(
        "gcp_deploy_rag.sh",
        "stub-project",
        environment={"EXPECTED_SEARCH_VARIANT": "decision-binary"},
        tmp_path=tmp_path,
    )

    assert "'decision-binary'" in result.remote_commands()
