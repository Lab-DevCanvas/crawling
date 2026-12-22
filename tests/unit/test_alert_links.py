"""모든 알림 끝에 찾아갈 자리가 붙는지 — 보내는 길목 하나에서, 겹치지 않게, 빠지면 빠졌다고."""

from __future__ import annotations

import pytest

from scripts.orchestration import notifications
from scripts.orchestration.notifications import (
    MAX_DESCRIPTION,
    LinkBases,
    Severity,
    WebhookTarget,
    build_payload,
    home_lines,
    notify,
)

BASES = LinkBases(
    airflow="http://airflow.example/",
    n8n="http://n8n.example",
    repo="https://github.com/example/repo",
)


@pytest.fixture
def posted(monkeypatch):
    sent: list[dict] = []
    monkeypatch.setattr(
        notifications, "_post", lambda url, payload, attachments=(): sent.append(payload)
    )
    return sent


def _description(payload: dict) -> str:
    return payload["embeds"][0]["description"]


def test_every_alert_gets_the_three_homes(posted):
    notify(WebhookTarget(url="https://hook", bases=BASES), "배포 실패", ["커밋: abc", "사유"])

    text = _description(posted[0])
    assert "**찾아갈 자리**" in text
    assert "- Airflow: http://airflow.example" in text
    assert "- n8n: http://n8n.example" in text
    assert "- 저장소: https://github.com/example/repo" in text


def test_a_single_line_alert_keeps_its_line_as_the_headline(posted):
    notify(WebhookTarget(url="https://hook", bases=BASES), "서버 검증 실패", ["youthcenter 실패"])

    assert "찾아갈 자리" not in posted[0]["content"]
    assert _description(posted[0]).startswith("youthcenter 실패")


def test_an_address_already_in_the_body_is_not_repeated():
    lines = ["- Airflow 회차: http://airflow.example/dags/x/runs/1"]
    written = home_lines(BASES, lines)
    assert not any(line.startswith("- Airflow:") for line in written)
    assert any(line.startswith("- n8n:") for line in written)


def test_an_empty_address_is_said_not_dropped():
    written = home_lines(LinkBases(airflow="http://a:8080"), ["본문"])
    assert any("N8N_BASE_URL" in line for line in written)
    assert any("REPO_BASE_URL" in line for line in written)


def test_a_report_that_already_named_the_missing_key_does_not_say_it_twice():
    written = home_lines(LinkBases(), ["- n8n 실행: 주소 설정이 비어 있다(N8N_BASE_URL를 ...)"])
    assert not any(line.startswith("- n8n:") for line in written)


def test_the_tail_survives_a_long_body():
    tail = home_lines(BASES, [])
    payload = build_payload(
        "t", ["첫 줄", "x" * (MAX_DESCRIPTION * 2)], Severity.FAILURE, tail=tail
    )
    description = _description(payload)
    assert len(description) <= MAX_DESCRIPTION
    assert description.endswith("- 저장소: https://github.com/example/repo")


def test_bases_come_from_settings_like_objects_and_environment_mappings():
    class Values:
        airflow_base_url = "a"
        n8n_base_url = "n"
        repo_base_url = "r"

    assert LinkBases.of(Values()) == LinkBases(airflow="a", n8n="n", repo="r")
    assert LinkBases.from_mapping({"N8N_BASE_URL": "n"}) == LinkBases(n8n="n")


def test_the_orchestrator_target_carries_the_bases(monkeypatch):
    from dags._config import NotificationConfig

    monkeypatch.setenv("FAILURE_WEBHOOK_URL", "https://hook")
    monkeypatch.setenv("AIRFLOW_BASE_URL", "http://air")
    monkeypatch.setenv("N8N_BASE_URL", "http://n8n")
    monkeypatch.setenv("REPO_BASE_URL", "https://repo")

    target = NotificationConfig.from_environment().target()

    assert target.url == "https://hook"
    assert target.bases == LinkBases(airflow="http://air", n8n="http://n8n", repo="https://repo")


def test_the_api_alerts_carry_the_bases():
    from src.infra.alerting import WebhookAlerts
    from src.shared.config import Settings

    alerts = WebhookAlerts.from_settings(
        Settings(failure_webhook_url="https://hook", airflow_base_url="http://air")
    )
    assert alerts._target.bases.airflow == "http://air"


def test_a_crashed_task_alert_links_its_own_run(posted):
    from logging import getLogger

    send = notifications.crash_alert(
        WebhookTarget(url="https://hook", bases=BASES), getLogger("t"), publish=False
    )

    class Instance:
        task_id = "collect"
        dag_id = "collect_sources"

    send({"task_instance": Instance(), "run_id": "scheduled__2026-12-22T03:00:00+00:00"})

    text = _description(posted[0])
    assert (
        "- Airflow 회차: http://airflow.example/dags/collect_sources/runs/scheduled__2026" in text
    )
    assert "- Airflow: http://airflow.example\n" not in text + "\n"


def test_every_dag_builds_its_alert_target_from_the_config():
    """DAG가 주소만 든 대상을 손으로 만들면 그 DAG의 알림만 링크가 빠진다."""
    from pathlib import Path

    for path in Path("dags").glob("*.py"):
        assert "WebhookTarget(url=" not in path.read_text(encoding="utf-8"), path


@pytest.mark.parametrize("key", ["N8N_BASE_URL", "AIRFLOW_BASE_URL", "REPO_BASE_URL"])
def test_n8n_receives_the_bases_for_its_own_alerts(key):
    """n8n의 자기 실패 알림도 같은 자리를 단다 — 엮는 스크립트가 넘기고, 설치가 컨테이너에 싣는다."""
    from pathlib import Path

    wire = Path("scripts/wire_n8n.sh").read_text(encoding="utf-8")
    setup = Path("scripts/setup_n8n.sh").read_text(encoding="utf-8")
    workflow = Path("deploy/n8n/marketing-publish.json").read_text(encoding="utf-8")
    assert f'printf "{key}=%s\\n"' in wire
    assert f'-e {key}="${{{key}:-}}"' in setup
    assert f"$env.{key}" in workflow
