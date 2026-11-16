"""실패를 알리는 진입점이 **부르는 쪽을 깨뜨리지 않는지**.

이 명령은 실패를 알리는 자리에서 불린다. 그래서 두 성질이 필요하다 — 주소가 없으면 조용히
꺼지고(그 사실은 말한다), 보내기가 어떻게 끝나든 **0으로 끝난다.** 종료 코드가 1이 되면 원래
실패 위에 "알림도 실패"가 덮여 사람이 보는 사유가 바뀐다.
"""

from __future__ import annotations

import pytest

from scripts import notify_failure


@pytest.fixture(autouse=True)
def _no_real_sending(monkeypatch):
    """바깥으로 나가지 않게 막는다 — 시험이 실제 웹훅을 때리면 안 된다."""
    sent: list[tuple] = []
    monkeypatch.setattr(notify_failure, "notify", lambda *args: _Delivery(sent, args))
    return sent


class _Delivery:
    """`notify`의 자리를 메우는 대역. 보낸 인자를 기록하고 결과처럼 생긴 값을 돌려준다."""

    value = "sent"

    def __init__(self, sent: list[tuple], args: tuple) -> None:
        sent.append(args)


def test_a_missing_address_is_not_a_failure(monkeypatch, _no_real_sending, capsys):
    """주소를 넣지 않은 환경(로컬·CI)에서 매번 실패가 쌓이면 아무도 알림을 보지 않게 된다."""
    monkeypatch.setenv("FAILURE_WEBHOOK_URL", "")
    from src.shared.config import get_settings

    get_settings.cache_clear()

    code = notify_failure.main(["--title", "제목", "--line", "한 줄"])

    get_settings.cache_clear()
    assert code == 0
    assert "notify_failure" in capsys.readouterr().out


def test_the_exit_code_is_always_zero(monkeypatch, _no_real_sending):
    """원래 실패 위에 "알림도 실패"가 덮이면 사람이 보는 사유가 바뀐다."""
    monkeypatch.setattr(notify_failure, "notify", lambda *args: _Boom())

    assert notify_failure.main(["--title", "제목"]) == 0


class _Boom:
    value = "failed"


def test_the_lines_are_passed_in_order(monkeypatch, _no_real_sending):
    """여러 줄을 받는다 — 사유가 한 줄로 들어가지 않는 경우가 대부분이다."""
    monkeypatch.setenv("FAILURE_WEBHOOK_URL", "https://example.invalid/hook")
    from src.shared.config import get_settings

    get_settings.cache_clear()

    notify_failure.main(["--title", "배포 실패", "--line", "첫째", "--line", "둘째"])

    get_settings.cache_clear()
    _target, title, lines, _severity = _no_real_sending[0]
    assert title == "배포 실패"
    assert lines == ["첫째", "둘째"]


def test_a_warning_is_sent_as_a_warning(monkeypatch, _no_real_sending):
    """실패와 경고를 같은 색으로 보내면 색이 아무 뜻도 갖지 않는다."""
    notify_failure.main(["--title", "제목", "--warning"])

    _target, _title, _lines, severity = _no_real_sending[0]
    assert severity is notify_failure.Severity.WARNING
