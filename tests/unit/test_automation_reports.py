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
