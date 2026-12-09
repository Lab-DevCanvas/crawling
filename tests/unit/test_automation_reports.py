"""자동화가 돈 내역이 **알림만 보고 파악되는지.**

이 검사가 지키는 셋:
1. 아무 일도 하지 않은 회차는 **조용하다**(그러지 않으면 같은 말이 매일 와서 읽히지 않는다).
2. 실제로 한 일은 **요약·링크·첨부**가 함께 간다(요약만 오면 다시 로그를 열어야 한다).
3. 길어도 **잘리지 않는다** — 목록의 뒤쪽이 잘리면 올라간 글 하나가 알림에서 사라진다.
"""

from __future__ import annotations

import logging

import pytest

from scripts.orchestration import links, notifications

LOGGER = logging.getLogger("test")
WEBHOOK = "https://discord.example/api/webhooks/1/abc"


class Spy:
    """보낸 것을 모아 두는 대역. 네트워크로 나가지 않는다."""

    def __init__(self) -> None:
        self.calls: list[tuple[dict[str, object], tuple[notifications.Attachment, ...]]] = []

    def __call__(
        self,
        url: str,
        payload: dict[str, object],
        attachments: tuple[notifications.Attachment, ...] = (),
    ) -> None:
        self.calls.append((payload, attachments))


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> Spy:
    sent = Spy()
    monkeypatch.setattr(notifications, "_post", sent)
    return sent


def test_a_report_carries_the_summary_and_the_file(spy: Spy):
    sent = notifications.automation_report(
        notifications.WebhookTarget(url=WEBHOOK),
        LOGGER,
        title="마케팅 발행",
        lines=["올림 1건", "- `x` 제목"],
        attachments=[notifications.Attachment(name="round.md", text="전문")],
    )

    assert sent
    payload, attachments = spy.calls[0]
    assert "마케팅 발행" in str(payload["content"])
    assert attachments[0].name == "round.md"


def test_a_missing_address_is_said_not_swallowed(spy: Spy):
    """링크가 없는 이유는 둘이다 — 그 작업에 기록이 없다 / 설정이 빠졌다. 구별되어야 한다."""
    notifications.automation_report(
        notifications.WebhookTarget(url=WEBHOOK),
        LOGGER,
        title="회차",
        lines=["한 일"],
        links=[links.airflow_run("", dag_id="publish_marketing", run_id="r1")],
    )

    body = str(spy.calls[0][0]["embeds"][0]["description"])  # type: ignore[index]
    assert "AIRFLOW_BASE_URL" in body


def test_a_record_that_does_not_exist_writes_no_line(spy: Spy):
    """손으로 돌린 회차에는 n8n 실행이 **없다.** 없는 것을 '설정 누락'으로 적으면 거짓이다."""
    notifications.automation_report(
        notifications.WebhookTarget(url=WEBHOOK),
        LOGGER,
        title="회차",
        lines=["한 일"],
        links=[links.n8n_execution("https://n8n.example", execution_id="")],
    )

    body = str(spy.calls[0][0]["embeds"][0]["description"])  # type: ignore[index]
    assert "n8n 실행" not in body


def test_a_long_list_is_split_not_cut(spy: Spy):
    """나누는 쪽을 고른 이유: 자르면 **올라간 글 하나가 알림에서 사라진다.**"""
    many = [f"- `platform{index}` 제목 {index}" * 20 for index in range(40)]

    notifications.automation_report(
        notifications.WebhookTarget(url=WEBHOOK), LOGGER, title="회차", lines=many
    )

    assert len(spy.calls) > 1, "한 메시지에 밀어 넣었다 — 뒤쪽이 잘린다"
    joined = "".join(str(call[0]["embeds"][0]["description"]) for call in spy.calls)  # type: ignore[index]
    assert "platform39" in joined, "마지막 줄이 사라졌다"


def test_the_file_is_attached_once(spy: Spy):
    """전문은 한 벌이면 된다. 나뉜 메시지마다 붙이면 같은 파일이 여러 번 간다."""
    notifications.automation_report(
        notifications.WebhookTarget(url=WEBHOOK),
        LOGGER,
        title="회차",
        lines=[f"- 줄 {index}" * 30 for index in range(60)],
        attachments=[notifications.Attachment(name="round.md", text="전문")],
    )

    with_file = [call for call in spy.calls if call[1]]
    assert len(with_file) == 1


def test_a_disabled_address_sends_nothing(spy: Spy):
    assert not notifications.automation_report(
        notifications.WebhookTarget(url=""), LOGGER, title="회차", lines=["한 일"]
    )
    assert spy.calls == []


# --- 긴 줄이 사라지지 않는지 ------------------------------------------------------
#
# 플랫폼이 거절 사유를 길게 돌려주는 일이 있다(HTML 오류 페이지, 긴 JSON). 그 사유가 알림에서
# 사라지면 **왜 못 올렸는지 아무 데서도 알 수 없다** — 사유는 다른 곳에 적히지 않는다.


def test_a_long_reason_survives_the_payload():
    """예전에는 두 가지가 겹쳐 2500자 줄이 1900자로 잘렸다: 자르기 표시에 개행이 있어 한 줄이
    두 줄로 쪼개졌고, 그러면 "첫 줄을 평문으로 올린다"는 규칙이 걸려 올린 줄이 평문 상한에서
    잘렸다."""
    reason = "- `x` 실패 — " + "E" * 2500

    chunks = notifications._chunks([reason, "- `y` 올림"], notifications.MAX_DESCRIPTION)
    payload = notifications.build_payload(
        "t", chunks[0].split(chr(10)), notifications.Severity.FAILURE
    )

    kept = str(payload.get("content", "")) + str(payload["embeds"][0]["description"])  # type: ignore[index]
    assert "E" * 2500 in kept, "긴 사유의 뒷부분이 사라졌다"


def test_an_inline_cut_does_not_split_the_line():
    """한 줄 안에서 자를 때 개행을 넣으면 그 줄이 두 줄이 되고, 받는 쪽 모양 규칙이 그 뒤를
    먹는다."""
    assert chr(10) not in notifications.INLINE_TRUNCATION_MARK


def test_no_part_exceeds_the_receiver_limit():
    """나눈 조각이 상한을 넘으면 받는 쪽이 그 메시지를 **거절한다** — 나눈 의미가 없어진다."""
    many = [f"- 줄 {index} " + "A" * 300 for index in range(80)]

    for part in notifications._chunks(many, notifications.MAX_DESCRIPTION):
        assert len(part) <= notifications.MAX_DESCRIPTION


def test_a_secret_does_not_leave_the_machine(monkeypatch):
    """가리기를 부르는 쪽에 맡겨 봤고, 세 길 중 둘이 잊었다 — 사고 보고만 지나갔고 발행
    회차의 보고와 침묵 알림은 그대로 나갔다. 그 보고에는 상대 서버가 돌려준 메시지가 실리고,
    그 메시지에는 요청 주소가 질의 문자열째로 들어온다.

    그래서 가리기를 **보내는 길목**에 두었다. 이 시험은 그 길목에서 실제로 나가는 몸통을
    본다 — 가리기를 어디서 부르는지가 아니라, **나간 글에 비밀값이 없는지**를.
    """
    sent: list[dict[str, object]] = []

    def capture(url, payload, attachments=()):
        sent.append(payload)

    monkeypatch.setattr(notifications, "_post", capture)

    delivery = notifications.notify(
        notifications.WebhookTarget(url="https://example.invalid/hook"),
        "회차가 깨졌다",
        ["RuntimeError: GET https://api.example/list?serviceKey=super-secret-value-1234"],
        sleep=lambda _seconds: None,
    )

    assert delivery is notifications.Delivery.SENT
    assert sent
    assert "super-secret-value-1234" not in str(sent[0])
    assert "GET https://api.example/list" in str(sent[0]), "본문까지 지워 버리면 보고가 쓸모없다"
