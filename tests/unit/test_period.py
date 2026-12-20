"""
src/collectors/period.py의 judge_period() 최소 테스트 — 기간 판정 5개 상태(ongoing/upcoming/always_open/
unknown/expired) 각각 하나씩 커버한다. 역할/범위: 이 모듈은 순수 함수라 외부 의존성 없이 빠르게 돈다 —
CI에서 항상 먼저 도는 스모크 테스트 성격.
"""

from datetime import date

from src.collectors.period import PeriodStatus, judge_period

TODAY = date(2026, 8, 24)


def test_expired_when_end_date_in_past():
    result = judge_period(end="20260101", today=TODAY)
    assert result["period_status"] == PeriodStatus.EXPIRED


def test_ongoing_when_end_date_today_or_future():
    result = judge_period(end="20261231", today=TODAY)
    assert result["period_status"] == PeriodStatus.ONGOING


def test_upcoming_when_only_future_start_date():
    result = judge_period(start="20261231", today=TODAY)
    assert result["period_status"] == PeriodStatus.UPCOMING


def test_always_open_when_hint_present():
    result = judge_period(always_open_hint=True, today=TODAY)
    assert result["period_status"] == PeriodStatus.ALWAYS_OPEN


def test_unknown_when_no_period_data():
    result = judge_period(today=TODAY)
    assert result["period_status"] == PeriodStatus.UNKNOWN


def test_a_far_future_end_means_no_end():
    """`2099-12-31`은 마감일이 아니라 "종료일 없음"이다 — 날짜로 두면 마감일로 읽힌다."""
    result = judge_period(end="2099-12-31", today=TODAY)

    assert result["period_status"] == PeriodStatus.ALWAYS_OPEN
    assert result["period_end"] is None
