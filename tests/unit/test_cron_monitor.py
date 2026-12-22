"""정기 감시 소식 — 주소를 DSN에서 바르게 만들고, 스케줄을 싣고, 실패해도 회차를 막지 않는지."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from scripts.orchestration.cron_monitor import (
    CheckIn,
    CronTarget,
    Schedule,
    check_in,
    dag_callbacks,
    payload,
)

DSN = "https://abc123@o9.ingest.us.sentry.io/4512"


def test_the_check_in_address_is_built_from_the_dsn():
    url = CronTarget(DSN).url("collect-sources")
    assert url == "https://o9.ingest.us.sentry.io/api/4512/cron/collect-sources/abc123/"


def test_a_malformed_dsn_gives_no_address():
    assert CronTarget("not a dsn").url("x") == ""
    assert CronTarget("https://o9.ingest.sentry.io/4512").url("x") == ""  # 키가 없다


def test_the_schedule_travels_with_every_check_in():
    body = payload(
        CheckIn.ERROR,
        Schedule(crontab="0 3,9 * * *", max_runtime=300),
        environment="prod",
    )
    assert body["status"] == "error"
    assert body["environment"] == "prod"
    assert body["monitor_config"] == {
        "schedule": {"type": "crontab", "value": "0 3,9 * * *"},
        "timezone": "UTC",
        "checkin_margin": 30,
        "max_runtime": 300,
    }


def test_an_empty_dsn_sends_nothing():
    assert check_in(CronTarget(""), "x", CheckIn.OK, Schedule("0 * * * *")) is False


def test_an_unreachable_receiver_does_not_raise():
    target = CronTarget("http://key@127.0.0.1:9/1")
    assert check_in(target, "x", CheckIn.OK, Schedule("0 * * * *")) is False


class _Receiver(BaseHTTPRequestHandler):
    seen: list[tuple[str, dict]] = []

    def do_POST(self):  # noqa: N802 - 표준 라이브러리의 이름
        length = int(self.headers["Content-Length"])
        _Receiver.seen.append((self.path, json.loads(self.rfile.read(length))))
        self.send_response(202)
        self.end_headers()

    def log_message(self, *_args):
        return


def test_the_dag_callbacks_send_ok_and_error():
    server = HTTPServer(("127.0.0.1", 0), _Receiver)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        target = CronTarget(f"http://key@127.0.0.1:{server.server_port}/77", environment="prod")
        on_ok, on_failed = dag_callbacks(target, "collect-sources", Schedule("0 3,9 * * *"))
        on_ok({})
        on_failed({})
    finally:
        server.shutdown()
    assert [path for path, _ in _Receiver.seen] == [
        "/api/77/cron/collect-sources/key/",
        "/api/77/cron/collect-sources/key/",
    ]
    assert [body["status"] for _, body in _Receiver.seen] == ["ok", "error"]


def test_the_collection_dag_reports_its_own_schedule():
    """감시가 보는 스케줄이 DAG의 스케줄과 같은 값이어야 한다 — 두 벌이면 한쪽만 바뀐다."""
    import ast
    from pathlib import Path

    source = Path("dags/collect_sources.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    called = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Schedule"
    ]
    assert called, "수집 DAG가 정기 감시를 걸지 않는다"
    crontab = next(kw.value for kw in called[0].keywords if kw.arg == "crontab")
    assert isinstance(crontab, ast.Name) and crontab.id == "SCHEDULE_UTC"
    assert "on_success_callback=ON_ROUND_OK" in source
    assert "on_failure_callback=ON_ROUND_FAILED" in source
