"""멈춘 컨테이너를 언제 다시 띄우고 언제 내버려 두는지 고정한다."""

import json
from pathlib import Path

import pytest

from scripts import watch_orchestrator_machine as watch

CRAWLING_ROOT = Path(__file__).resolve().parents[2]

NOW = 1_800_000_000.0
HEALTHY = {
    "metadatabase": {"status": "healthy"},
    "scheduler": {"status": "healthy"},
    "triggerer": {"status": None},
    "dag_processor": {"status": "healthy"},
}
ONE = watch.Watched("taco-x", "http://127.0.0.1:1/", limit=3)


def test_airflow_is_healthy_without_the_component_we_do_not_run():
    assert watch.airflow_problem(json.dumps(HEALTHY)) == ""


@pytest.mark.parametrize("part", ["metadatabase", "scheduler", "dag_processor"])
def test_a_component_without_a_heartbeat_is_a_problem_even_when_the_page_answers(part):
    body = json.dumps(HEALTHY | {part: {"status": "unhealthy"}})

    assert part in watch.airflow_problem(body)


@pytest.mark.parametrize("body", ["<html>", "{}", "[]"])
def test_an_unreadable_answer_is_a_problem(body):
    assert watch.airflow_problem(body)


class Machine:
    """감시가 도는 기계. 컨테이너의 상태를 바꾸고 1분씩 흘려보낸다."""

    def __init__(self, monkeypatch):
        self.running, self.uptime, self.problem = True, 9999.0, ""
        self.restarts, self.told, self.seen, self.now = 0, [], {}, NOW
        monkeypatch.setattr(
            watch, "container_state", lambda name, *, now: (self.running, self.uptime)
        )
        monkeypatch.setattr(watch, "probe", lambda one: self.problem)
        monkeypatch.setattr(watch, "_docker", self._docker)
        monkeypatch.setattr(
            watch, "_tell", lambda one, problem, outcome, logs: self.told.append(outcome)
        )

    def _docker(self, *arguments, timeout=60):
        self.restarts += arguments[0] == "restart"
        return "ok"

    def minutes(self, count, *, dry_run=False):
        for _ in range(count):
            self.seen = watch.check(ONE, self.seen, now=self.now, dry_run=dry_run)
            self.now += 60


@pytest.fixture
def machine(monkeypatch):
    return Machine(monkeypatch)


def test_a_container_that_stays_stuck_is_restarted_once_and_reported(machine):
    machine.problem = "멈춤"
    machine.minutes(2)
    assert machine.restarts == 0, "한두 번의 느린 응답으로 돌고 있는 회차를 끊으면 안 된다"

    machine.minutes(1)
    assert machine.restarts == 1
    assert machine.told == ["다시 띄웠다"]


def test_failures_must_be_consecutive(machine):
    for problem in ("멈춤", "멈춤", "", "멈춤", "멈춤"):
        machine.problem = problem
        machine.minutes(1)

    assert machine.restarts == 0


def test_a_container_that_just_started_is_given_time(machine):
    machine.problem, machine.uptime = "아직 뜨는 중", 60
    machine.minutes(10)

    assert machine.restarts == 0


def test_a_restart_that_did_not_help_is_not_repeated(machine):
    machine.problem = "멈춤"
    machine.minutes(30)

    assert machine.restarts == 1
    assert len(machine.told) == 2, "낫지 않았다는 사실을 한 번만 알린다"

    machine.problem = ""
    machine.minutes(60)
    machine.problem = "멈춤"
    machine.minutes(3)
    assert machine.restarts == 2, "한 시간 뒤의 새 고장은 다시 띄운다"


def test_a_container_someone_stopped_is_left_alone(machine):
    machine.running, machine.problem = False, ""
    machine.minutes(30)

    assert machine.restarts == 0
    assert len(machine.told) == 1


def test_a_dry_run_touches_nothing(machine):
    machine.problem = "멈춤"
    machine.minutes(5, dry_run=True)

    assert machine.restarts == 0 and machine.told == []


def test_the_uptime_is_read_from_what_docker_prints(monkeypatch):
    monkeypatch.setattr(watch, "_docker", lambda *a, **k: "running 2027-01-15T08:00:00.123456789Z")

    assert watch.container_state("x", now=NOW) == (True, 0)


def test_the_count_survives_between_runs(monkeypatch, tmp_path):
    monkeypatch.setenv("STATE_DIRECTORY", str(tmp_path))
    monkeypatch.setattr(watch, "WATCHED", (ONE,))
    monkeypatch.setattr(watch, "container_state", lambda name, *, now: (True, 9999.0))
    monkeypatch.setattr(watch, "probe", lambda one: "멈춤")

    watch.main([])
    watch.main([])

    assert json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))["taco-x"] == {
        "failures": 2
    }


def test_the_deploy_installs_the_watcher_and_it_runs_where_the_deploy_puts_it():
    deploy = (CRAWLING_ROOT / "scripts/gcp_deploy_airflow.sh").read_text(encoding="utf-8")
    unit = (CRAWLING_ROOT / "deploy/airflow/taco-orchestrator-watch.service").read_text(
        encoding="utf-8"
    )

    assert "deploy/airflow/taco-orchestrator-watch.service" in deploy
    assert "deploy/airflow/taco-orchestrator-watch.timer" in deploy
    assert "systemctl enable --now taco-orchestrator-watch.timer" in deploy
    assert "/current/scripts/watch_orchestrator_machine.py" in unit
    assert "https://" not in unit, "알림 주소는 비밀값이다"


def test_the_watcher_looks_at_the_containers_the_scripts_create():
    created = "".join(
        (CRAWLING_ROOT / path).read_text(encoding="utf-8")
        for path in ("scripts/gcp_deploy_airflow.sh", "scripts/setup_n8n.sh")
    )

    for one in watch.WATCHED:
        assert one.name in created
