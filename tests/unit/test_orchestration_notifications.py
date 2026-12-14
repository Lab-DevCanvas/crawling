"""
실패를 보내는 쪽의 계약.

이 모듈이 틀리면 둘 중 하나가 된다: **알림이 오지 않는데 아무도 모르거나**, 보내기 실패가
멀쩡한 수집 회차를 빨간불로 만든다. 둘 다 밖에서 보이지 않으므로 여기서 고정한다.
"""

from __future__ import annotations

import json
import logging
import urllib.error
from types import SimpleNamespace

import pytest

from scripts.orchestration import notifications
from scripts.orchestration.notifications import (
    MAX_CONTENT,
    MAX_DESCRIPTION,
    TIMEOUT_SECONDS,
    TRUNCATION_MARK,
    Delivery,
    Severity,
    WebhookTarget,
    build_content,
    build_payload,
    crash_alert,
    notify,
    readiness,
)


def _readable(payload: dict) -> str:
    """보낸 몸통에서 **사람이 읽는 글 전부**를 모은다.

    평문과 상자 중 한쪽만 보면, 다른 쪽에만 글이 들어간 날 확인이 조용히 통과한다. 받는 쪽이
    둘 중 무엇으로 읽든 사람에게 닿아야 하므로 둘을 합쳐 본다.
    """
    pieces = [str(payload.get("content", ""))]
    for embed in payload.get("embeds", []):
        pieces += [str(embed.get("title", "")), str(embed.get("description", ""))]
    return "\n".join(pieces)


@pytest.fixture
def sent(monkeypatch):
    """보낸 것을 담아 두는 가짜 전송. 실제로 나가는 요청은 없다."""
    captured: list[tuple[str, str]] = []

    def fake_post(url: str, payload: dict, attachments: tuple = ()) -> None:
        captured.append((url, _readable(payload)))

    monkeypatch.setattr("scripts.orchestration.notifications._post", fake_post)
    return captured


# ---------------------------------------------------------------------------
# 꺼짐과 보냄을 구별한다
# ---------------------------------------------------------------------------
def test_an_empty_address_turns_the_alert_off(sent):
    """주소를 넣지 않은 환경에서 매번 실패가 쌓이는 쪽이 더 나쁘다."""
    assert notify(WebhookTarget(url=""), "제목", ["사유"]) is Delivery.DISABLED
    assert sent == []


def test_whitespace_is_not_an_address(sent):
    """빈칸만 든 설정값을 주소로 보면, 보낼 수 없는 곳에 매번 보내려 한다."""
    assert notify(WebhookTarget(url="   "), "제목", ["사유"]) is Delivery.DISABLED
    assert sent == []


def test_being_off_is_not_reported_as_sent(sent):
    """구별하지 않으면 "실패가 없다"와 "알림이 꺼져 있었다"를 가를 수 없고, 꺼진 줄 모르고
    조용한 화면을 믿게 된다."""
    off = notify(WebhookTarget(url=""), "제목", ["사유"])
    on = notify(WebhookTarget(url="https://example.invalid/hook"), "제목", ["사유"])

    assert off is not on


def test_readiness_says_which_state_it_is_in():
    assert "꺼짐" in readiness(WebhookTarget(url=""))
    assert "켜짐" in readiness(WebhookTarget(url="https://example.invalid/hook"))


# ---------------------------------------------------------------------------
# 보내기 실패가 부르는 쪽을 실패시키지 않는다
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "error",
    [urllib.error.URLError("끊김"), OSError("소켓"), ValueError("주소 모양")],
)
def test_a_send_failure_is_a_value_not_an_exception(monkeypatch, error):
    """웹훅이 죽었다고 수집 회차를 실패로 기록하면, 고칠 곳이 아닌 곳에 빨간불이 켜지고
    "수집이 실패했다"는 거짓이 이력에 남는다."""

    def raising(url: str, payload: dict, attachments: tuple = ()) -> None:
        raise error

    monkeypatch.setattr("scripts.orchestration.notifications._post", raising)

    assert notify(WebhookTarget(url="https://example.invalid/hook"), "제목", ["사유"]) is (
        Delivery.FAILED
    )


def test_a_successful_send_reports_sent(sent):
    result = notify(WebhookTarget(url="https://example.invalid/hook"), "제목", ["사유"])

    assert result is Delivery.SENT
    assert len(sent) == 1


def test_the_address_is_trimmed_before_sending(sent):
    """설정값 끝의 빈칸이 주소에 붙으면 보내기가 실패한다."""
    notify(WebhookTarget(url="  https://example.invalid/hook  "), "제목", ["사유"])

    assert sent[0][0] == "https://example.invalid/hook"


# ---------------------------------------------------------------------------
# 보내는 글
# ---------------------------------------------------------------------------
def test_the_title_and_every_line_are_included():
    content = build_content("수집 회차 실패", ["소스 2개 실패", "alpha, beta"])

    assert "수집 회차 실패" in content
    assert "소스 2개 실패" in content
    assert "alpha, beta" in content


def test_a_long_message_is_cut_instead_of_dropped():
    """길다는 이유로 **아무것도 보내지 않는 쪽**이 더 나쁘다. 실패가 열세 소스에서 한꺼번에
    나면 글이 길어지는데, 그때가 바로 알림이 필요한 순간이다."""
    content = build_content("제목", ["가" * 5000])

    assert len(content) <= MAX_CONTENT
    assert content.endswith(TRUNCATION_MARK)


def test_a_short_message_is_not_marked_as_cut():
    assert not build_content("제목", ["짧음"]).endswith(TRUNCATION_MARK)


def test_the_payload_is_json_with_the_content(sent):
    notify(WebhookTarget(url="https://example.invalid/hook"), "제목", ["사유"])
    _, content = sent[0]

    # 보내는 모양이 받는 쪽의 계약이다 — 바뀌면 받는 쪽이 조용히 빈 메시지를 받는다.
    assert json.dumps({"content": content}, ensure_ascii=False)


def test_the_timeout_is_bounded():
    """제한 시간이 없으면 받는 쪽이 느릴 때 작업이 끝나지 않는다."""
    assert 1 <= TIMEOUT_SECONDS <= 60


# ---------------------------------------------------------------------------
# 작업이 **죽을** 때도 보낸다 — 가장 큰 실패 부류가 알림 밖에 있었다
# ---------------------------------------------------------------------------
class _Recorder:
    """로그를 모으는 대역.

    `error`까지 받는 이유: 알림으로 나간 것은 **작업 로그에도** 남는다(`log_incident`). 화면과
    기계의 컨테이너 로그는 작업 로그만 보여 주므로, 전문을 알림에만 실으면 화면을 보는 사람은
    "종료 코드 1"까지만 읽는다 — 실제로 색인 회차가 아홉 번 실패하는 동안 그랬다.
    """

    def __init__(self) -> None:
        self.lines: list[str] = []

    def warning(self, *args: object) -> None:
        self.lines.append(" ".join(str(part) for part in args))

    def error(self, *args: object) -> None:
        self.lines.append(" ".join(str(part) for part in args))


def test_a_crashed_task_sends_an_alert(sent):
    """알림이 판정 작업 안에만 있으면 **판정이 돌지 않는 실패는 아무 알림도 내지 않는다.**

    앞 작업이 예외로 죽으면 판정은 기본 규칙에 따라 건너뛰어진다. 그 경로로 죽는 것이 오히려
    더 심한 실패다 — 접속 수단·인증·제한 시간 쪽이고, 손을 써야 할 일이 더 크다.
    """
    send = crash_alert(WebhookTarget(url="https://example.invalid/hook"), _Recorder())

    send({"task_instance": SimpleNamespace(task_id="index", dag_id="index_changes")})

    assert len(sent) == 1
    assert "index_changes" in sent[0][1]
    assert "index" in sent[0][1]


def test_a_crash_alert_says_where_to_look_first():
    """ "죽었다"만 오면 받는 사람이 어디를 볼지 모른다."""
    content: list[str] = []
    send = crash_alert(WebhookTarget(url="https://example.invalid/hook"), _Recorder())

    import scripts.orchestration.notifications as module

    original = module._post
    module._post = lambda url, payload, attachments=(): content.append(_readable(payload))
    try:
        send({"task_instance": SimpleNamespace(task_id="t", dag_id="d")})
    finally:
        module._post = original

    # 전에는 "접속 수단·인증·제한 시간을 먼저 본다"는 **안내 문구**를 보냈다. 그 글로 받는
    # 사람이 할 수 있는 일은 로그를 보러 가는 것뿐이어서, 알림이 하는 일이 깨우기밖에 없었다.
    # 지금은 예외가 맥락에 있으면 역추적을 싣고, 없으면 그 사실을 말한다 — 이 시험의 맥락에는
    # 예외가 없으므로 뒤쪽이다.
    assert "꺼내지 못했다" in content[0], "예외를 못 읽었다는 사실을 말하지 않았다"
    assert "로그" in content[0]


def test_a_crash_alert_still_sends_when_the_context_shape_is_unknown(sent):
    """이름을 못 읽었다는 이유로 포기하면, 맥락 모양이 바뀐 날 알림이 통째로 사라진다 —
    그 사실은 아무것도 실패시키지 않으므로 아무도 모른다."""
    send = crash_alert(WebhookTarget(url="https://example.invalid/hook"), _Recorder())

    send("맥락이 아닌 것")

    assert len(sent) == 1


def test_a_crash_alert_does_not_raise_when_sending_fails(monkeypatch):
    """콜백이 예외를 올리면 오케스트레이터가 그것을 또 다루게 되고, 원래 실패 사유가 가려진다."""

    def raising(url: str, payload: dict, attachments: tuple = ()) -> None:
        raise OSError("끊김")

    monkeypatch.setattr("scripts.orchestration.notifications._post", raising)
    send = crash_alert(WebhookTarget(url="https://example.invalid/hook"), _Recorder())

    send({"task_instance": SimpleNamespace(task_id="t", dag_id="d")})


def test_a_crash_alert_is_off_when_no_address_is_set(sent):
    send = crash_alert(WebhookTarget(url=""), _Recorder())

    send({"task_instance": SimpleNamespace(task_id="t", dag_id="d")})

    assert sent == []


# ---------------------------------------------------------------------------
# 한 눈에 읽히게 — 그리고 모양을 모르는 받는 쪽도 읽을 수 있게
# ---------------------------------------------------------------------------
def test_the_payload_carries_both_a_plain_line_and_a_box():
    """상자만 보내면 **그 모양을 모르는 받는 쪽에는 아무것도 보이지 않는다.**"""
    payload = build_payload("색인 회차 실패", ["사유 한 줄"], Severity.FAILURE)

    assert payload["content"], "평문이 비어 있다 — 상자를 모르는 받는 쪽에 아무것도 닿지 않는다"
    assert payload["embeds"], "상자가 없다"


@pytest.mark.parametrize("severity", list(Severity))
def test_every_severity_has_its_own_colour_and_words(severity):
    """색만 다르고 글자가 같으면, **색을 못 보는 경우 그 구분이 사라진다.**

    앞머리를 **평문 한 줄에서** 찾는다. 전에는 평문과 상자가 같은 제목을 각각 들고 있었고,
    받는 쪽이 둘을 위아래로 보여 주므로 화면에 같은 줄이 두 번 찍혔다 — 그 반복이 "알림이
    똑같은 말을 두 번 한다"는 모습으로 보였다. 지금은 제목이 평문에만 있다.
    """
    payload = build_payload("제목", ["본문"], severity)
    box = payload["embeds"][0]

    assert isinstance(box["color"], int)
    assert payload["content"].startswith("["), "심각도를 글자로도 말하지 않는다"
    assert payload["content"] != "제목"
    assert "제목" not in str(box.get("description", "")), "제목이 상자에도 또 적혔다"


def test_colours_do_not_repeat_across_severities():
    """두 심각도가 같은 색이면 받는 사람이 색으로 가를 수 없다."""
    colours = {build_payload("t", ["b"], severity)["embeds"][0]["color"] for severity in Severity}

    assert len(colours) == len(list(Severity))


def test_a_long_body_is_cut_and_says_so():
    """길다는 이유로 **아무것도 보내지 않는 쪽**이 더 나쁘다 — 그때가 알림이 필요한 순간이다."""
    payload = build_payload("제목", ["가" * 10000], Severity.WARNING)
    description = payload["embeds"][0]["description"]

    assert len(description) <= MAX_DESCRIPTION
    assert description.endswith(TRUNCATION_MARK)


def test_the_default_severity_is_failure():
    """기본이 더 약하면 **실제 실패가 경고로 보이는** 쪽으로 조용히 기울어진다."""
    captured: list[dict] = []
    import scripts.orchestration.notifications as module

    original = module._post
    module._post = lambda url, payload, attachments=(): captured.append(payload)
    try:
        notify(WebhookTarget(url="https://example.invalid/hook"), "제목", ["본문"])
    finally:
        module._post = original

    expected = build_payload("제목", ["본문"], Severity.FAILURE)["embeds"][0]["color"]
    assert captured[0]["embeds"][0]["color"] == expected


# ---------------------------------------------------------------------------
# **보내는 쪽을 밝히지 않으면 받는 쪽이 거절한다**
#
# 이 저장소의 알림은 한 번도 도착한 적이 없었다. 받는 쪽 앞단(CDN)이 기본 `User-Agent`를 막아
# `HTTP 403 error code 1010`으로 거절했고, 보내는 쪽은 그것을 "보내기 실패"로만 기록했다 —
# 수집·배포·검증의 모든 알림이 조용히 사라졌고, 채널이 비어 있어서 사람은 "알릴 일이 없었다"로
# 읽었다. 헤더 한 줄이 빠지면 그 상태로 돌아간다.
# ---------------------------------------------------------------------------
def test_the_request_names_the_sender(monkeypatch):
    import scripts.orchestration.notifications as module

    seen: dict[str, object] = {}

    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(request, timeout=None):
        seen["headers"] = dict(request.header_items())
        return _Response()

    monkeypatch.setattr(module.urllib.request, "urlopen", fake_urlopen)

    module._post("https://example.invalid/hook", {"content": "x"})

    # 헤더 이름의 대소문자는 표준 라이브러리가 바꾼다 — 소문자로 견준다.
    headers = {name.lower(): value for name, value in seen["headers"].items()}
    assert headers.get("User-agent".lower()) == module.USER_AGENT
    assert headers.get("content-type") == "application/json"


def test_the_sender_name_carries_no_identity():
    """바깥에 내보내는 이름에 저장소·사람·연락처를 적지 않는다."""
    import scripts.orchestration.notifications as module

    name = module.USER_AGENT.lower()

    for forbidden in ("taco", "infocroll", "@", "http"):
        assert forbidden not in name, f"보내는 쪽 이름에 {forbidden}이 들어 있다"


# ---------------------------------------------------------------------------
# 같은 고장이 두 번 가지 않는가
# ---------------------------------------------------------------------------


def _crash_context(error: BaseException | None) -> dict[str, object]:
    """오케스트레이터가 죽음 콜백에 넘기는 맥락의 모양."""
    return {
        "task_instance": None,
        "task": "judge",
        "dag": "collect_sources",
        "exception": error,
        "run_id": "run-1",
    }


def test_a_judged_failure_is_not_alerted_twice(monkeypatch, caplog):
    """판정이 알린 실패를 죽음 콜백이 **다시** 알리지 않는다.

    판정하는 작업은 알림을 보낸 뒤에 실패로 올린다(먼저 올리면 알림이 나가지 않는다). 그 올림이
    작업을 실패시키므로 `on_failure_callback`도 깨어난다 — 표식이 없으면 같은 고장이 두 개로
    온다.

    두 번 오는 것보다 나쁜 것은 두 번째 글이 사실과 다르다는 점이다: 그쪽은 "판정까지 가지
    못했다"고 적는데, 방금 판정이 돌아 첫 알림을 보냈다.
    """
    sent: list[str] = []
    monkeypatch.setattr(
        notifications,
        "notify",
        lambda *args, **kwargs: sent.append(args[1]) or notifications.Delivery.SENT,
    )
    monkeypatch.setattr(
        notifications,
        "notify_incident",
        lambda *args, **kwargs: sent.append(args[1]) or notifications.Delivery.SENT,
    )

    with caplog.at_level(logging.INFO):
        notifications.crash_alert(
            notifications.WebhookTarget(url="https://x.invalid"), logging.getLogger("t")
        )(_crash_context(notifications.AlreadyReported("수집이 한 건도 들어오지 않았다")))

    assert sent == [], f"같은 고장을 두 번째로 알렸다: {sent}"
    assert "이미 알렸" in caplog.text, (
        "보내지 않기로 한 것을 로그에 남기지 않으면, 알림이 오지 않은 것과 가릴 수 없다"
    )


def test_a_crash_before_the_judging_still_alerts(monkeypatch):
    """판정이 **돌지 못한** 실패는 그대로 알린다 — 그 쪽이 오히려 더 심한 고장이다.

    접속 수단이 없거나 인증이 끊겼거나 제한 시간을 넘긴 경우다. 중복을 막다가 이것까지 막으면,
    가장 큰 실패 부류가 알림 밖으로 나간다.
    """
    sent: list[str] = []
    monkeypatch.setattr(
        notifications,
        "notify_incident",
        lambda *args, **kwargs: sent.append(args[1]) or notifications.Delivery.SENT,
    )
    monkeypatch.setattr(
        notifications,
        "notify",
        lambda *args, **kwargs: sent.append(args[1]) or notifications.Delivery.SENT,
    )

    notifications.crash_alert(
        notifications.WebhookTarget(url="https://x.invalid"), logging.getLogger("t")
    )(_crash_context(ConnectionError("원격 접속이 끊겼다")))

    assert len(sent) == 1, "판정이 못 돈 실패가 알림 밖으로 나갔다"


def test_the_marker_is_a_kind_not_a_message():
    """표식은 예외의 **종류**다 — 사유 글자를 맞춰 보면 문장을 고치는 날 조용히 깨진다."""
    assert issubclass(notifications.AlreadyReported, RuntimeError)
