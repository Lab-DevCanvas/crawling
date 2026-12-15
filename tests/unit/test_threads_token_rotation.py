"""갱신한 토큰이 **다음 갱신까지 버티는지** 보는 판정을 고정한다.

왜 중요한가: 플랫폼이 토큰 수명을 줄이는 날, 겉으로 달라지는 것은 아무것도 없다. 갱신도
저장도 발행도 성공한다. 그러다 어느 날 토큰이 만료된 채 하루가 지나고 그날 발행만 조용히
실패한다 — 그 하루 전에 말하게 하는 것이 이 판정이다.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.core.services.marketing.token_rotation import (
    DAY_SECONDS,
    days_of,
    rotation_warning,
)

CRAWLING_ROOT = Path(__file__).resolve().parents[2]


def test_a_comfortable_lifetime_says_nothing():
    """60일짜리를 7일마다 갱신하면 할 말이 없다 — 경고 없는 것이 정상이다."""
    assert rotation_warning(60 * DAY_SECONDS, every_days=7) == ""


def test_a_lifetime_shorter_than_the_gap_is_called_out():
    """수명이 주기보다 짧으면 **그 사이에 만료된다.** 가장 분명한 고장이다."""
    warning = rotation_warning(3 * DAY_SECONDS, every_days=7)

    assert warning and "만료" in warning


def test_a_lifetime_that_cannot_survive_one_miss_is_called_out():
    """한 번 밀리면 죽는 수명도 말한다.

    갱신은 네트워크·플랫폼 점검·밀린 작업으로 한 번쯤 건너뛴다. 그때도 살아 있어야 한다.
    """
    warning = rotation_warning(10 * DAY_SECONDS, every_days=7)

    assert warning and "밀려도" in warning or "밀리면" in warning


def test_an_already_dead_token_is_not_called_healthy():
    assert rotation_warning(0, every_days=7)


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(0, 0), (DAY_SECONDS - 1, 0), (DAY_SECONDS, 1), (5_182_892, 59)],
)
def test_days_round_down(seconds, expected):
    """남은 일수는 **내림한다** — 올리면 마지막 날을 있다고 세게 된다."""
    assert days_of(seconds) == expected


def test_the_schedule_and_the_script_agree_on_the_gap():
    """작업이 도는 주기와 스크립트에 넘기는 주기가 **같은 수**인지 본다.

    어긋나면 판정이 거짓말을 한다 — 한 달에 한 번 돌면서 "7일마다 도니 괜찮다"고 말하는 식이다.
    그 거짓말은 토큰이 실제로 끊기는 날까지 아무도 발견하지 못한다.
    """
    workflow = (CRAWLING_ROOT / ".github" / "workflows" / "threads-token.yml").read_text(
        encoding="utf-8"
    )

    assert "--every-days 7" in workflow
    # 주 1회(요일 자리가 정해져 있고 날짜 자리는 비어 있다).
    schedule = [line for line in workflow.splitlines() if "cron:" in line][0]
    fields = schedule.split('"')[1].split()
    assert fields[2] == "*" and fields[4] != "*", f"주 1회가 아니다: {fields}"


def test_the_secret_name_matches_what_the_app_reads():
    """갱신이 쓰는 이름과 앱이 읽는 이름이 같은지 본다 — 다르면 옛 토큰을 계속 읽는다."""
    script = (CRAWLING_ROOT / "scripts" / "marketing" / "refresh_threads_token.py").read_text(
        encoding="utf-8"
    )
    settings = (CRAWLING_ROOT / "src" / "shared" / "config" / "settings.py").read_text(
        encoding="utf-8"
    )

    assert 'SECRET_NAME = "MARKETING_THREADS_ACCESS_TOKEN"' in script
    assert "marketing_threads_access_token" in settings
