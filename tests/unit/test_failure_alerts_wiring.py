"""실패가 **사람에게 가는 길**이 끊기지 않았는지.

알림은 끊겨도 아무것도 실패하지 않는다 — 그래서 조용히 끊긴다. 배포가 실패했는데 알림이 가지
않으면 서버에는 옛 버전이 남고, "왜 새 기능이 없나"로 한참 뒤에 드러난다.

여기서 보는 것은 **배선**이다(보내는 내용과 묶는 규칙은
`tests/unit/test_server_error_alerts.py`가 갖는다).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
ENTRY_POINT = "scripts/notify_failure.py"


@pytest.mark.parametrize(
    "script",
    ["scripts/gcp_deploy_rag.sh", "scripts/gcp_deploy.sh", "scripts/gcp_deploy_airflow.sh"],
)
def test_every_deploy_script_reports_its_own_failure(script):
    """되돌림 분기 하나에만 붙이면 **그 앞에서 죽는 경우**가 조용히 끝난다 — `trap`으로 건다."""
    text = (CRAWLING_ROOT / script).read_text(encoding="utf-8")

    assert "trap notify_deploy_failure EXIT" in text, f"{script}가 실패를 알리지 않는다"
    assert ENTRY_POINT.split("/")[-1] in text


@pytest.mark.parametrize(
    "script",
    ["scripts/gcp_deploy_rag.sh", "scripts/gcp_deploy.sh", "scripts/gcp_deploy_airflow.sh"],
)
def test_the_alert_does_not_change_the_exit_code(script):
    """원래 실패 위에 "알림도 실패"가 덮이면 사람이 보는 사유가 바뀐다."""
    text = (CRAWLING_ROOT / script).read_text(encoding="utf-8")

    assert (
        "|| true"
        in text.split("trap notify_deploy_failure")[0].split("notify_deploy_failure()")[-1]
    ), "알림 실패가 종료 코드를 바꾼다"
    assert 'exit "$code"' in text, "원래 종료 코드를 그대로 내보내지 않는다"


def test_the_workflow_reports_a_failure_that_the_scripts_cannot_see():
    """스크립트가 아예 돌지 못한 경우(체크아웃·자격증명·비밀값 단계)는 그 trap이 안 걸린다."""
    workflow = (CRAWLING_ROOT / ".github/workflows/deploy-gcp.yml").read_text(encoding="utf-8")

    assert "if: failure()" in workflow
    assert ENTRY_POINT in workflow


def test_the_machine_watcher_is_installed_and_scheduled():
    """기계 안 감시는 배포가 심는다 — 심지 않으면 그 기계는 영원히 자기 상태를 말하지 않는다."""
    deploy = (CRAWLING_ROOT / "scripts/gcp_deploy_rag.sh").read_text(encoding="utf-8")

    assert "watch_rag_machine.py" in deploy, "감시 스크립트를 올리지 않는다"
    assert "taco-rag-watch.timer" in deploy, "감시 타이머를 켜지 않는다"
    assert '"$SENDER"/*.py' in deploy, "보내는 묶음을 통째로 올리지 않는다"
    assert "systemctl start taco-rag-watch.service" in deploy, "올린 감시가 도는지 확인하지 않는다"


@pytest.mark.parametrize("watcher", ["watch_rag_machine.py", "watch_orchestrator_machine.py"])
def test_an_installed_watcher_runs_without_our_dependencies(tmp_path, watcher):
    """기계에 설치되는 모양 그대로 옮겨 실제로 돌린다.

    그 기계에는 이 저장소의 패키지가 없다. `-S`로 설치된 패키지를 가리면 표준 라이브러리 밖의
    불러오기와 빠진 모듈이 여기서 드러난다. 드러나지 않으면 감시가 조용히 죽은 채로 남는다.
    """
    package = tmp_path / "scripts"
    shutil.copytree(CRAWLING_ROOT / "scripts/orchestration", package / "orchestration")
    shutil.copy(CRAWLING_ROOT / "scripts/console.py", package)
    # RAG 기계는 감시를 묶음 바깥에 둔다. 오케스트레이터 기계는 저장소 모양 그대로다.
    home = tmp_path if watcher == "watch_rag_machine.py" else package
    shutil.copy(CRAWLING_ROOT / "scripts" / watcher, home)

    done = subprocess.run(
        [sys.executable, "-S", str(home / watcher), "--dry-run"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={"PYTHONUTF8": "1"},
        timeout=60,
        check=False,
    )

    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("unit", ["taco-rag-watch.service", "taco-rag-watch.timer"])
def test_the_watcher_units_exist(unit):
    assert (CRAWLING_ROOT / "deploy/rag-maintenance" / unit).is_file()


def test_the_watcher_unit_does_not_carry_the_secret():
    """유닛 파일은 저장소에 있고 배포가 그대로 올린다 — 주소를 적으면 비밀값이 저장소에 들어온다."""
    unit = (CRAWLING_ROOT / "deploy/rag-maintenance/taco-rag-watch.service").read_text(
        encoding="utf-8"
    )

    assert "EnvironmentFile=" in unit
    assert "https://" not in unit


def test_the_watcher_says_nothing_when_the_machine_is_fine(monkeypatch):
    """ "괜찮다"를 주기적으로 보내면 채널이 그 글로 덮이고 사람이 알림을 읽지 않게 된다."""
    from scripts import watch_rag_machine

    monkeypatch.setattr(watch_rag_machine, "container_problems", lambda: [])
    monkeypatch.setattr(watch_rag_machine, "disk_problems", lambda *args: [])
    sent: list[object] = []
    monkeypatch.setattr(
        watch_rag_machine, "notify", lambda *args, **kwargs: sent.append((args, kwargs))
    )

    assert watch_rag_machine.main([]) == 0
    assert not sent


def test_the_warning_carries_the_logs_of_the_container_that_broke(monkeypatch):
    """ "상태가 exited다"만 오면 받는 사람이 할 수 있는 일은 그 기계에 접속하는 것뿐이다."""
    from scripts import watch_rag_machine

    monkeypatch.setattr(
        watch_rag_machine, "container_problems", lambda: ["taco-rag-pilot-api-1: 상태가 exited다"]
    )
    monkeypatch.setattr(watch_rag_machine, "disk_problems", lambda *args: [])
    monkeypatch.setattr(
        watch_rag_machine, "_docker", lambda *args: "Traceback: AI_POSTGRES_DSN이 비었다"
    )
    sent: list[tuple] = []
    monkeypatch.setattr(
        watch_rag_machine, "notify", lambda *args, **kwargs: _Sent(sent, (args, kwargs))
    )

    watch_rag_machine.main([])

    (attachment,) = sent[0][1]["attachments"]
    assert "taco-rag-pilot-api-1" in attachment.text, "어느 컨테이너의 글인지 가릴 수 없다"
    assert "AI_POSTGRES_DSN이 비었다" in attachment.text


def test_a_full_disk_alone_does_not_pull_logs(monkeypatch):
    """차 가는 디스크에 글을 더 쓰는 일이 된다 — 그리고 로그가 그 사유를 말해 주지 않는다."""
    from scripts import watch_rag_machine

    monkeypatch.setattr(watch_rag_machine, "container_problems", lambda: [])
    monkeypatch.setattr(watch_rag_machine, "disk_problems", lambda *args: ["디스크 90%"])
    sent: list[tuple] = []
    monkeypatch.setattr(
        watch_rag_machine, "notify", lambda *args, **kwargs: _Sent(sent, (args, kwargs))
    )

    watch_rag_machine.main([])

    assert sent[0][1]["attachments"] == ()


def test_a_crash_loop_is_reported(monkeypatch):
    """재시작을 반복하는 컨테이너는 **죽어가는 중**이다 — 바깥의 health는 통과할 수도 있다."""
    from scripts import watch_rag_machine

    monkeypatch.setattr(watch_rag_machine, "_docker", lambda *args: "running 7")

    problems = watch_rag_machine.container_problems()

    assert problems and all("재시작" in problem for problem in problems)


def test_a_missing_container_is_reported(monkeypatch):
    """내려 둔 것이 아니라 **죽어서 사라진** 경우가 있다."""
    from scripts import watch_rag_machine

    monkeypatch.setattr(watch_rag_machine, "_docker", lambda *args: "")

    assert watch_rag_machine.container_problems()


def test_the_watcher_reports_what_it_found(monkeypatch, capsys):
    """찾은 것을 **출력에도** 남긴다 — 타이머 로그가 사람이 보는 유일한 자리다."""
    from scripts import watch_rag_machine

    monkeypatch.setattr(watch_rag_machine, "container_problems", lambda: ["api: 상태가 exited다"])
    monkeypatch.setattr(watch_rag_machine, "disk_problems", lambda *args: [])
    sent: list[tuple] = []
    monkeypatch.setattr(watch_rag_machine, "notify", lambda *args, **kwargs: _Sent(sent, args))

    assert watch_rag_machine.main([]) == 0

    out = capsys.readouterr().out
    assert "exited" in out
    assert sent, "찾았는데 보내지 않았다"


class _Sent:
    value = "sent"

    def __init__(self, sent: list[tuple], args: tuple) -> None:
        sent.append(args)


def test_the_dry_run_does_not_send(monkeypatch, capsys):
    """사람이 그 기계에서 확인할 때 쓰는 길 — 확인하다가 채널에 알림이 가면 안 된다."""
    from scripts import watch_rag_machine

    monkeypatch.setattr(watch_rag_machine, "container_problems", lambda: ["무언가"])
    monkeypatch.setattr(watch_rag_machine, "disk_problems", lambda *args: [])
    sent: list[tuple] = []
    monkeypatch.setattr(watch_rag_machine, "notify", lambda *args, **kwargs: _Sent(sent, args))

    assert watch_rag_machine.main(["--dry-run"]) == 0
    assert not sent


def test_a_full_disk_is_reported(monkeypatch):
    """PostgreSQL이 쓸 자리를 잃으면 색인이 멈추고, 그 멈춤은 "결과가 조금 옛것"으로만 보인다."""
    from collections import namedtuple

    from scripts import watch_rag_machine

    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(watch_rag_machine.shutil, "disk_usage", lambda path: usage(100, 99, 1))

    problems = watch_rag_machine.disk_problems()

    assert problems and "디스크" in problems[0]


def test_a_roomy_disk_is_not_reported(monkeypatch):
    from collections import namedtuple

    from scripts import watch_rag_machine

    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(watch_rag_machine.shutil, "disk_usage", lambda path: usage(100, 10, 90))

    assert watch_rag_machine.disk_problems() == []


def test_a_missing_docker_is_not_a_crash(monkeypatch):
    """docker가 없는 환경에서 이 감시가 터지면, 감시가 알림을 막는 자리가 된다."""
    from scripts import watch_rag_machine

    monkeypatch.setattr(watch_rag_machine.shutil, "which", lambda name: None)

    assert watch_rag_machine._docker("inspect") == ""


def test_a_running_container_is_not_reported(monkeypatch):
    """괜찮을 때 아무것도 보내지 않는다 — 채널이 "괜찮다"로 덮이면 사람이 알림을 읽지 않는다."""
    from scripts import watch_rag_machine

    monkeypatch.setattr(watch_rag_machine, "_docker", lambda *args: "running 0")

    assert watch_rag_machine.container_problems() == []


def test_a_docker_that_fails_is_not_a_crash(monkeypatch):
    """조회가 실패하는 것과 컨테이너가 죽은 것을 **같은 모양**으로 알린다 — 감시가 터지면 안 된다."""
    import subprocess

    from scripts import watch_rag_machine

    monkeypatch.setattr(watch_rag_machine.shutil, "which", lambda name: "/usr/bin/docker")

    def boom(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="docker", timeout=1)

    monkeypatch.setattr(watch_rag_machine.subprocess, "run", boom)

    assert watch_rag_machine._docker("inspect") == ""


def test_a_nonzero_docker_exit_is_empty(monkeypatch):
    """종료 코드가 0이 아니면 그 출력을 믿지 않는다 — 반쯤 읽은 상태로 판단하지 않는다."""
    import subprocess

    from scripts import watch_rag_machine

    monkeypatch.setattr(watch_rag_machine.shutil, "which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(
        watch_rag_machine.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args, 1, stdout="무언가", stderr=""),
    )

    assert watch_rag_machine._docker("inspect") == ""


@pytest.mark.parametrize(
    "script",
    ["scripts/gcp_deploy_rag.sh", "scripts/gcp_deploy.sh", "scripts/gcp_deploy_airflow.sh"],
)
def test_nothing_overwrites_the_handler_that_reports_the_failure(script):
    """`trap`은 **겹치지 않고 치환된다.** 임시 파일을 지우려고 `trap`을 한 번 더 걸면 그것이
    알림 handler를 덮어 알림이 영구히 꺼지고, 그 꺼짐은 아무것도 실패시키지 않으므로
    **배포가 실패한 날에만** 드러난다 — 실제로 두 스크립트가 그 상태였고, 그래서 RAG 배포가
    조용히 실패했다. 지울 것은 handler 안에서 지운다.

    위의 배선 시험은 handler가 **걸려 있는지**만 보고, 그 뒤에 덮이는 것은 보지 못했다.
    """
    text = (CRAWLING_ROOT / script).read_text(encoding="utf-8")
    installs = [
        line.strip()
        for line in text.splitlines()
        if line.strip().startswith("trap ") and line.rstrip().endswith("EXIT")
    ]

    assert len(installs) <= 1, f"{script}에 EXIT trap이 둘 이상이다 — 뒤가 앞을 덮는다: {installs}"
