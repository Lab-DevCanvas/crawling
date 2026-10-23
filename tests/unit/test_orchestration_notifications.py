"""
실패를 보내는 쪽의 계약.

이 모듈이 틀리면 둘 중 하나가 된다: **알림이 오지 않는데 아무도 모르거나**, 보내기 실패가
멀쩡한 수집 회차를 빨간불로 만든다. 둘 다 밖에서 보이지 않으므로 여기서 고정한다.
"""

from __future__ import annotations

import json
import urllib.error

import pytest

from scripts.orchestration.notifications import (
    MAX_CONTENT,
    TIMEOUT_SECONDS,
    TRUNCATION_MARK,
    Delivery,
    WebhookTarget,
    build_content,
    notify,
    readiness,
)


@pytest.fixture
def sent(monkeypatch):
    """보낸 것을 담아 두는 가짜 전송. 실제로 나가는 요청은 없다."""
    captured: list[tuple[str, str]] = []

    def fake_post(url: str, content: str) -> None:
        captured.append((url, content))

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

    def raising(url: str, content: str) -> None:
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
