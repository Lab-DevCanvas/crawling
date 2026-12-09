"""발행을 **n8n이 돌린다**는 사실이 코드에 실제로 서 있는지.

이 검사가 지키는 셋:
1. DAG는 **깨우고 끝낸다** — 회차를 직접 돌리면 가벼운 일이 오케스트레이터 워커를 쥔다.
2. 깨울 수 없는 상태를 **초록으로 두지 않는다** — 그 침묵이 이 설계에서 가장 비싸다.
3. 회차가 아예 돌지 못한 침묵을 **하루 + 유예** 기준으로 잡는다.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from scripts.orchestration.marketing import (
    GRACE_HOURS,
    build_marketing_command,
    silence_reason,
    trigger_failure_reason,
    trigger_is_unset,
    trigger_payload,
)

CRAWLING_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = CRAWLING_ROOT / "deploy" / "n8n" / "marketing-publish.json"
NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


# --- 깨우기 ---------------------------------------------------------------------


def test_the_dag_only_wakes_n8n():
    """DAG가 컨테이너를 띄우면 재시도의 주인이 둘이 된다 — 둘이면 서로를 모른 채 돈다."""
    source = (CRAWLING_ROOT / "dags" / "publish_marketing.py").read_text(encoding="utf-8")

    assert "run_entrypoint" not in source, "DAG가 아직 회차를 직접 돌린다"
    assert "X-Taco-Token" in source, "머리말 없이 깨운다 — 주소만 알면 발행이 돈다"


@pytest.mark.parametrize(
    ("url", "secret", "expected"),
    [
        ("", "s", "N8N_MARKETING_WEBHOOK_URL"),
        ("https://n8n.example/webhook/x", "", "N8N_WEBHOOK_SECRET"),
        ("https://n8n.example/webhook/x", "s", ""),
    ],
)
def test_a_trigger_that_cannot_fire_says_so(url: str, secret: str, expected: str):
    """주소가 없으면 발행은 영영 돌지 않는다. 그런데 작업은 초록이 된다 — 그것을 막는다."""
    reason = trigger_failure_reason(url=url, secret=secret)

    assert expected in reason if expected else reason == ""


def test_a_trigger_that_was_never_set_up_is_not_a_failure():
    """켜지 않은 상태를 실패로 두면 키를 넣기 전까지 매일 빨간불이 켜지고, 사람이 이미 아는
    사실을 매일 알리는 신호는 며칠 안에 무시된다 — 그 무시는 진짜 실패에도 이어진다."""
    assert trigger_is_unset(url="", secret="")


def test_a_half_configured_trigger_is_a_failure():
    """주소만 넣고 머리말을 잊은 날을 조용히 넘기면 "넣었는데 안 돈다"가 되고, 그 쪽이
    가장 찾기 어렵다."""
    assert not trigger_is_unset(url="https://n8n.example/webhook/x", secret="")
    assert trigger_failure_reason(url="https://n8n.example/webhook/x", secret="")


def test_the_payload_carries_the_handles_back():
    """회차 식별자와 리비전이 없으면 알림에서 실행 기록으로 돌아갈 길이 끊긴다."""
    payload = trigger_payload(run_id="run-1", revision="abc123", lookback_days=3)

    assert payload == {"airflow_run_id": "run-1", "revision": "abc123", "lookback_days": 3}


def test_the_round_command_passes_the_handles_on():
    command = build_marketing_command(
        lookback_days=3, n8n_execution_id="e9", airflow_run_id="run-1"
    )

    assert "--n8n-execution-id" in command
    assert "e9" in command
    assert "--airflow-run-id" in command


def test_empty_handles_are_not_passed():
    """빈 값을 넘기면 진입점이 빈 글자를 식별자로 받아 알림에 빈 링크를 만든다."""
    assert "--n8n-execution-id" not in build_marketing_command(lookback_days=3)


# --- 침묵 ----------------------------------------------------------------------


def test_a_round_that_reported_in_time_is_silent():
    receipt = {"finished_at": (NOW - timedelta(hours=2)).isoformat()}

    assert silence_reason(receipt, now=NOW) == ""


def test_a_round_that_went_quiet_is_named():
    receipt = {"finished_at": (NOW - timedelta(hours=30)).isoformat()}

    reason = silence_reason(receipt, now=NOW)

    assert "보고하지 않았다" in reason
    assert str(GRACE_HOURS) in reason, "기준을 적지 않으면 받는 사람이 판단할 수 없다"


def test_the_grace_is_on_top_of_a_day():
    """하루에 한 번 도는 일이므로, 하루가 지난 직후를 침묵으로 부르면 매일 거짓 알림이 온다."""
    assert silence_reason({"finished_at": (NOW - timedelta(hours=25)).isoformat()}, now=NOW) == ""
    assert silence_reason({"finished_at": (NOW - timedelta(hours=28)).isoformat()}, now=NOW) != ""


def test_no_receipt_counts_as_silence():
    """쪽지가 없는 것과 고장은 바깥에서 구별되지 않는다 — 조용한 쪽을 고르면 고장이 묻힌다."""
    assert silence_reason(None, now=NOW) != ""


def test_a_broken_receipt_counts_as_silence():
    assert silence_reason({"finished_at": "어제쯤"}, now=NOW) != ""


def test_a_naive_timestamp_is_read_as_utc():
    """시간대 없는 글자를 거절하면, 쪽지 모양이 조금 바뀐 날 감시가 통째로 멈춘다."""
    receipt = {"finished_at": (NOW - timedelta(hours=2)).replace(tzinfo=None).isoformat()}

    assert silence_reason(receipt, now=NOW) == ""


# --- 워크플로 정의 ----------------------------------------------------------------


def test_the_workflow_is_in_the_repository():
    """n8n 볼륨에만 있으면 CI가 못 보고 기계가 날아가면 복구할 수 없다."""
    assert WORKFLOW.is_file()
    json.loads(WORKFLOW.read_text(encoding="utf-8"))


def test_the_workflow_checks_the_header_before_running():
    document = json.loads(WORKFLOW.read_text(encoding="utf-8"))
    kinds = [node["type"] for node in document["nodes"]]

    assert "n8n-nodes-base.webhook" in kinds
    assert "n8n-nodes-base.if" in kinds, "머리말을 보지 않고 바로 돌린다"


def test_the_workflow_retries_the_round():
    """재시도의 주인이 n8n이라고 정했으므로, 그 설정이 실제로 켜져 있어야 한다."""
    document = json.loads(WORKFLOW.read_text(encoding="utf-8"))
    runner = next(
        node for node in document["nodes"] if node["type"] == "n8n-nodes-base.executeCommand"
    )

    assert runner["retryOnFail"] is True
    assert runner["maxTries"] >= 2


def test_the_workflow_says_when_it_dies_itself():
    """n8n이 코드를 부르지도 못한 경우에는 코드가 말할 수 없다 — 그 한 줄이 필요하다."""
    document = json.loads(WORKFLOW.read_text(encoding="utf-8"))
    kinds = [node["type"] for node in document["nodes"]]

    assert "n8n-nodes-base.httpRequest" in kinds


def test_the_workflow_uses_no_credential_store():
    """자격증명은 그 기계의 열쇠로 암호화되어 저장소에 담기지 않는다 — 담을 수 없는 것에
    운영을 매달면 '배포가 전부 넣는다'가 깨진다."""
    document = json.loads(WORKFLOW.read_text(encoding="utf-8"))

    assert all("credentials" not in node for node in document["nodes"])
