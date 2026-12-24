"""실패 알림이 오류 추적의 사건으로도 남는지 — 길목 하나에서, 한 번만, 비밀값 없이."""

from __future__ import annotations

import http.client
import json
import logging
import traceback
import urllib.error

import pytest

from scripts.orchestration import error_events, notifications
from scripts.orchestration.error_events import ErrorEvents, build_event, environment_name
from scripts.orchestration.notifications import (
    Attachment,
    Delivery,
    Severity,
    WebhookTarget,
    notify,
)
from src.infra import error_tracking_sentry as server

DSN = "https://public@sentry.invalid/42"
EVENTS = ErrorEvents(dsn=DSN, org_slug="taco", environment="production", release="abc123")
KNOWN = "https://sentry.io/organizations/taco/issues/?query=id%3A" + "a" * 32

TRACEBACK = """수집을 시작한다
Traceback (most recent call last):
  File "/app/scripts/run_collectors.py", line 12, in main
    run()
  File "/usr/lib/python3.13/site-packages/httpx/_client.py", line 9, in get
    raise ConnectError("no route")
httpx.ConnectError: no route

During handling of the above exception, another exception occurred:

Traceback (most recent call last):
  File "/app/scripts/run_collectors.py", line 30, in main
    raise CollectorError("소스가 답하지 않는다")
src.shared.errors.collection.CollectorError: 소스가 답하지 않는다
"""


class _Answer:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


@pytest.fixture
def sent(monkeypatch):
    """추적 서비스로 나간 요청과 채널로 나간 본문을 함께 모은다."""
    seen = {"events": [], "posts": []}

    def open_url(request, timeout):
        seen["events"].append(request)
        return _Answer()

    monkeypatch.setattr(error_events.urllib.request, "urlopen", open_url)
    monkeypatch.setattr(
        notifications, "_post", lambda url, payload, files: seen["posts"].append(payload)
    )
    return seen


def _event(request) -> dict:
    return json.loads(request.data.split(b"\n")[2])


def _target(**changes) -> WebhookTarget:
    return WebhookTarget(**{"url": "https://hook.invalid/x", "errors": EVENTS, **changes})


def test_a_failure_alert_carries_the_link_to_its_event(sent):
    files = (Attachment("traceback.txt", TRACEBACK),)
    delivery = notify(
        _target(), "수집 실패", ["youthcenter가 멈췄다"], attachments=files, trace_id="run-1"
    )
    assert delivery is Delivery.SENT
    (request,) = sent["events"]
    event = _event(request)
    assert request.full_url == "https://sentry.invalid/api/42/envelope/"
    assert f"query=id%3A{event['event_id']}" in json.dumps(sent["posts"][0])
    assert event["tags"]["trace_id"] == "run-1"
    assert (event["environment"], event["release"]) == ("production", "abc123")
    (raised,) = event["exception"]["values"]
    assert raised["type"].endswith("CollectorError"), "마지막에 난 것이 보고할 고장이다"
    assert raised["value"] == "소스가 답하지 않는다"
    assert [one["lineno"] for one in raised["stacktrace"]["frames"]] == [30]
    assert "traceback.txt" in request.data.decode()


@pytest.mark.parametrize("severity", [Severity.WARNING, Severity.SUCCESS])
def test_only_failures_become_events(sent, severity):
    notify(_target(), "하루 요약", ["별일 없다"], severity)
    assert sent["events"] == [] and len(sent["posts"]) == 1


def test_a_warning_can_ask_to_be_tracked(sent):
    notify(_target(), "컨테이너 멈춤", ["n8n"], Severity.WARNING, track=True)
    assert len(sent["events"]) == 1


def test_an_event_already_left_by_the_batch_is_reused(sent):
    """컨테이너 안에서 이미 남긴 사건을 또 만들면 고장 하나의 횟수가 둘로 갈린다."""
    log = Attachment("log.txt", f"Sentry에 회차 중단을 남겼다: {KNOWN}\n{TRACEBACK}")
    notify(_target(), "수집 실패", ["멈췄다"], attachments=(log,))
    assert sent["events"] == []
    assert KNOWN in json.dumps(sent["posts"][0])


def test_a_link_already_in_the_body_is_not_repeated(sent):
    notify(_target(), "수집 실패", [f"Sentry: {KNOWN}"])
    assert sent["events"] == []
    assert json.dumps(sent["posts"][0]).count("Sentry: ") == json.dumps(
        notifications.build_payload("수집 실패", [f"Sentry: {KNOWN}"], Severity.FAILURE)
    ).count("Sentry: ")


def test_a_split_report_is_one_event(sent):
    lines = ["가" * 900 for _ in range(12)]
    notifications.automation_report(
        _target(),
        logging.getLogger("t"),
        title="발행",
        lines=lines,
        severity=Severity.FAILURE,
    )
    assert len(sent["posts"]) > 1 and len(sent["events"]) == 1


def test_secrets_do_not_reach_the_event(sent):
    key = "abcdef" * 4
    notify(
        _target(),
        "실패",
        [f"https://a.invalid/?serviceKey={key}"],
        attachments=(Attachment("l", f"token={key}"),),
    )
    assert key not in sent["events"][0].data.decode()


def test_without_an_address_the_alert_is_as_before(sent):
    notify(_target(errors=ErrorEvents()), "실패", ["x"])
    assert sent["events"] == [] and len(sent["posts"]) == 1


def test_an_unreachable_tracker_does_not_stop_the_alert(sent, monkeypatch):
    def refuse(request, timeout):
        raise urllib.error.URLError("닿지 않는다")

    monkeypatch.setattr(error_events.urllib.request, "urlopen", refuse)
    assert notify(_target(), "실패", ["x"]) is Delivery.SENT
    assert "Sentry" not in json.dumps(sent["posts"][0])


def test_a_missing_webhook_still_leaves_the_event(sent):
    assert notify(_target(url=""), "실패", ["x"]) is Delivery.DISABLED
    assert len(sent["events"]) == 1


def test_the_same_failure_on_another_day_is_the_same_group():
    def group(title):
        return build_event(EVENTS, title, ["x"], signature="KeyError:1")["fingerprint"]

    assert group("마케팅 발행 · 2026-12-24") == group("마케팅 발행 · 2026-12-25")
    assert group("수집 실패") != group("색인 실패")


@pytest.mark.parametrize(
    ("raw", "name"), [("prod", "production"), ("", "production"), ("local", "local")]
)
def test_one_environment_has_one_name(raw, name):
    assert environment_name(raw) == name == server.environment_name(raw)


def test_both_senders_make_the_same_link():
    tracker = server.SentryErrors(
        DSN, org_slug="taco", sample_rate=1, environment="x", machine="m", release="r"
    )
    assert tracker._url("a" * 32) == EVENTS.link("a" * 32) == KNOWN
    tracker.close()


@pytest.mark.parametrize("dsn", ["", "nonsense", "https://sentry.invalid/42", "https://k@h/x"])
def test_an_unusable_address_is_off(dsn):
    assert error_events.parse_dsn(dsn) is None


@pytest.mark.parametrize(
    "broken", ["https://k@h:notaport/1", "https://k@o1.ingest.sentry.io/1"], ids=["port", "answer"]
)
def test_a_broken_tracker_never_stops_the_alert(monkeypatch, broken):
    def answer(*_args, **_kwargs):
        raise http.client.BadStatusLine("nonsense")

    monkeypatch.setattr(error_events.urllib.request, "urlopen", answer)
    assert error_events.record(ErrorEvents(dsn=broken), "제목", ["\ud800 깨진 글자"]) == []


def test_old_log_links_are_not_taken_for_this_failure(sent):
    old = "https://sentry.io/organizations/x/issues/?query=id%3A" + "a" * 32
    events = ErrorEvents(dsn=DSN, org_slug="x")
    kept = error_events.record(events, "제목", ["사유"], files=[("log", old)])
    fresh = error_events.record(events, "제목", ["사유"], files=[("log", old)], reuse=False)
    assert kept == [f"Sentry: {old}"]
    assert fresh and old not in fresh[0]


def test_every_linked_failure_of_a_round_is_shown(sent):
    links = [f"https://sentry.io/organizations/x/issues/?query=id%3A{c * 32}" for c in "abc"]
    found = error_events.record(
        ErrorEvents(dsn=DSN), "제목", ["사유"], files=[("log", "\n".join([*links, links[0]]))]
    )
    assert found == [f"Sentry: {one}" for one in links]


def test_a_grouped_exception_keeps_its_type_and_place():
    try:
        try:
            raise ValueError("안쪽")
        except ValueError as inner:
            raise ExceptionGroup("묶음", [inner]) from None
    except ExceptionGroup as group:
        text = "".join(traceback.format_exception(group))
    event = error_events.build_event(ErrorEvents(), "제목", ["사유"], full=text)
    found = event["exception"]["values"][0]
    assert found["type"] == "ValueError"
    assert found["stacktrace"]["frames"]


def test_personal_values_do_not_leave_with_the_event(sent):
    error_events.record(
        ErrorEvents(dsn=DSN, org_slug="x"),
        "제목",
        ["010-1234-5678 a@example.com"],
        files=[("log", "input_value='홍길동', input_type=str")],
    )
    body = sent["events"][-1].data.decode()
    for gone in ("1234-5678", "example.com"):
        assert gone not in body
