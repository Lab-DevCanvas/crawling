"""알림이 **실제로 나가는 모양** — 첨부, 한 번만 적힌 제목, 거절 받았을 때.

## 왜 이 확인이 필요한가

이 저장소의 알림은 한 번도 도착하지 않은 적이 있다. 받는 쪽 앞단이 기본 보내는 이름을 막아
거절했고, 보내는 쪽은 그것을 "보내기 실패"로만 기록했다 — 채널이 비어 있어서 사람은 "알릴 일이
없었다"로 읽었다. 보내는 모양은 **눈으로 확인할 수 없는 자리**라 기계가 봐야 한다.
"""

from __future__ import annotations

import json
import urllib.error

import pytest

from scripts.orchestration.diagnostics import command_report
from scripts.orchestration.notifications import (
    RETRY_LIMIT,
    USER_AGENT,
    Attachment,
    Delivery,
    Severity,
    WebhookTarget,
    build_payload,
    notify,
    notify_incident,
)

TARGET = WebhookTarget(url="https://example.invalid/hook")


class _Sink:
    """보낸 요청을 기억하고, 정해 둔 응답을 돌려주는 대역."""

    def __init__(self, *errors: BaseException) -> None:
        self.requests: list[object] = []
        self._errors = list(errors)

    def __call__(self, request, timeout=None):  # noqa: ANN001 - urlopen 자리를 대신한다
        self.requests.append(request)
        if self._errors:
            raise self._errors.pop(0)
        return _Response()


class _Response:
    def __enter__(self):
        return self

    def __exit__(self, *_: object) -> None:
        return None


def _too_many(retry_after: str | None = None) -> urllib.error.HTTPError:
    headers = {"Retry-After": retry_after} if retry_after else {}
    return urllib.error.HTTPError("u", 429, "slow down", headers, None)  # type: ignore[arg-type]


@pytest.fixture
def sink(monkeypatch):
    def install(*errors: BaseException) -> _Sink:
        made = _Sink(*errors)
        monkeypatch.setattr("urllib.request.urlopen", made)
        return made

    return install


# ---------------------------------------------------------------------------
# 같은 글을 두 번 적지 않는다
# ---------------------------------------------------------------------------
def test_the_title_is_written_once():
    """전에는 평문과 상자가 **같은 제목을 각각** 들고 있어 화면에 같은 줄이 두 번 찍혔다.

    그 반복은 읽는 사람에게 "내용이 없다"는 인상을 준다 — 실제로 그렇게 보였다.
    """
    payload = build_payload("색인 회차 실패", ["종료 코드 1"], Severity.FAILURE)

    assert "색인 회차 실패" in str(payload["content"])
    assert "title" not in payload["embeds"][0], "상자가 제목을 또 들고 있다"


def test_the_plain_line_carries_the_first_reason_and_the_box_does_not_repeat_it():
    """상자를 보여 주지 않는 받는 쪽에서도 **무엇이 왜**까지는 읽혀야 한다.

    그리고 그 줄은 **한 번만** 나타난다. 평문과 상자가 둘 다 들고 있으면 받는 쪽이 둘을
    위아래로 보여 주므로 화면에 같은 줄이 두 번 찍힌다.
    """
    payload = build_payload(
        "색인 회차 실패", ["종료 코드 1로 끝났다", "종류: ValueError"], Severity.FAILURE
    )

    assert "종료 코드 1로 끝났다" in str(payload["content"])
    assert "종료 코드 1로 끝났다" not in str(payload["embeds"][0]["description"])
    assert "종류: ValueError" in str(payload["embeds"][0]["description"])


def test_a_single_line_stays_in_the_box():
    """올려 보내고 상자를 비우면 **받는 쪽이 그 상자를 거절한다.**"""
    payload = build_payload("색인 회차 실패", ["종료 코드 1로 끝났다"], Severity.FAILURE)

    assert str(payload["embeds"][0]["description"]).strip()


def test_the_footer_carries_the_handle_to_find_the_logs():
    payload = build_payload(
        "서버 오류",
        ["종류: KeyError"],
        Severity.FAILURE,
        trace_id="req-7",
        signature="KeyError:abc",
    )

    footer = str(payload["embeds"][0]["footer"]["text"])
    assert "req-7" in footer, "찾아갈 손잡이가 없다"
    assert "KeyError:abc" in footer, "같은 고장을 묶을 글자가 없다"


# ---------------------------------------------------------------------------
# 첨부
# ---------------------------------------------------------------------------
def test_the_attachment_goes_as_a_file_with_the_payload(sink):
    made = sink()

    assert notify(TARGET, "t", ["l"], attachments=(Attachment("traceback.txt", "줄1\n줄2"),)) is (
        Delivery.SENT
    )

    (request,) = made.requests
    body = request.data.decode("utf-8")
    assert request.headers["Content-type"].startswith("multipart/form-data; boundary=")
    assert 'name="payload_json"' in body, "몸통을 함께 보내지 않았다"
    assert 'filename="traceback.txt"' in body, "파일 이름을 붙이지 않았다"
    assert "줄1\n줄2" in body, "첨부 내용이 비었다"


def test_without_an_attachment_the_body_stays_plain_json(sink):
    """첨부가 없을 때까지 multipart로 보내면 **모든 알림이 그 모양에 매인다.**"""
    made = sink()

    notify(TARGET, "t", ["l"])

    (request,) = made.requests
    assert request.headers["Content-type"] == "application/json"
    assert json.loads(request.data.decode("utf-8"))["content"]


def test_the_sender_names_itself(sink):
    """받는 쪽 앞단이 기본 이름을 막는다 — 이 헤더가 없어 **모든 알림이 거절당한 적이 있다.**"""
    made = sink()

    notify(TARGET, "t", ["l"])

    assert made.requests[0].headers["User-agent"] == USER_AGENT
    assert "taco" not in USER_AGENT.lower(), "보내는 이름에 저장소를 드러낸다"


def test_an_incident_is_sent_as_summary_plus_file(sink):
    made = sink()
    report = command_report(command="x", exit_code=1, stdout="", stderr="ValueError: 왜")

    notify_incident(TARGET, "색인 회차 실패", report, lead=["종료 코드 1로 끝났다"])

    body = made.requests[0].data.decode("utf-8")
    assert "종료 코드 1로 끝났다" in body, "사람이 적은 사유가 맨 앞에 오지 않았다"
    assert f'filename="{report.filename}"' in body


# ---------------------------------------------------------------------------
# 거절 받았을 때 — 묶지 않기로 한 결정의 대가를 여기서 받는다
# ---------------------------------------------------------------------------
def test_a_rate_limited_alert_is_sent_again(sink):
    """사건을 **하나도 놓지 않기로** 했으니, 거절을 보내기 실패로 적으면 그 결정이 뒤집힌다."""
    made = sink(_too_many("0.01"))
    waited: list[float] = []

    assert notify(TARGET, "t", ["l"], sleep=waited.append) is Delivery.SENT
    assert len(made.requests) == 2, "다시 보내지 않았다"
    assert waited == [0.01], "받는 쪽이 말해 준 시간을 기다리지 않았다"


def test_it_gives_up_instead_of_waiting_forever(sink):
    made = sink(*[_too_many("0.01") for _ in range(RETRY_LIMIT + 2)])

    assert notify(TARGET, "t", ["l"], sleep=lambda _: None) is Delivery.FAILED
    assert len(made.requests) == RETRY_LIMIT, "정한 횟수보다 많이 보냈다"


def test_a_long_wait_is_refused_rather_than_held(sink):
    """받는 쪽이 한 시간을 기다리라고 하면 **포기한다** — 알림 하나가 회차를 붙들면 안 된다."""
    made = sink(_too_many("3600"))

    assert notify(TARGET, "t", ["l"], sleep=lambda _: None) is Delivery.FAILED
    assert len(made.requests) == 1


def test_another_failure_is_not_retried(sink):
    """400대 거절은 다시 보내도 같다 — 되풀이하면 그 회차만 느려진다."""
    made = sink(urllib.error.HTTPError("u", 404, "gone", {}, None))  # type: ignore[arg-type]

    assert notify(TARGET, "t", ["l"]) is Delivery.FAILED
    assert len(made.requests) == 1


def test_no_address_means_disabled_not_failed(sink):
    """꺼진 것과 실패한 것을 가른다 — 가르지 않으면 조용한 화면을 믿게 된다."""
    made = sink()

    assert notify(WebhookTarget(url="  "), "t", ["l"]) is Delivery.DISABLED
    assert not made.requests
