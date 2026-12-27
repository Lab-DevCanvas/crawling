"""
사람인 수집이 **오늘 칸에 없던 공고**를 다시 찾아 받는지 고정한다.

왜 필요한가: 사람인은 늦게 올라온 공고도 시작일 칸에 싣는다. 오늘 칸만 보면 그 공고는 다음 날부터
볼 자리가 없는데, 오류가 나지 않아 회차는 늘 성공으로 끝난다.
"""

import json
from datetime import UTC, date, datetime

import pytest

from src.collectors.job.saramin import client, collector, parser
from src.collectors.outcome import CollectorContext
from src.shared.errors.collection import FailureKind, ItemDetailError

TODAY = date(2026, 12, 10)


def _job(rec_idx: int, opening: str, closing: str, kind: str = "OPEN") -> dict:
    return {
        "rec_idx": rec_idx,
        "company_nm": "회사",
        "title": f"공고 {rec_idx}",
        "opening_date": opening,
        "closing_date": closing,
        "schedule_type": kind,
    }


def _month(*jobs: dict) -> str:
    days: dict[str, list[dict]] = {}
    for job in jobs:
        key = job["closing_date"] if job["schedule_type"] == "CLOSE" else job["opening_date"]
        days.setdefault(key, []).append(job)
    return json.dumps({"success": True, "data": {"list": days}})


@pytest.fixture
def saramin(monkeypatch):
    months = {
        "202611": _month(
            _job(1, "20261109", "20261231"),  # 되돌아보는 기간보다 앞
            _job(2, "20261120", "20261231"),
        ),
        "202612": _month(
            _job(3, "20261208", "20261231"),
            _job(4, "20261209", "20261231"),
            _job(5, "20261209", "20261209"),  # 이미 마감
            _job(6, "20261210", "20261231"),
            _job(7, "20261215", "20261231"),  # 아직 시작 전
        ),
    }
    monkeypatch.setattr(client, "fetch_calendar_raw", months.__getitem__)
    monkeypatch.setattr(collector, "today_kst", lambda: TODAY)
    subject = collector.SaraminCollector()
    monkeypatch.setattr(subject, "_fetch_detail", lambda item: {})
    return subject


def _know(subject, *ids: str) -> None:
    subject.prepare(CollectorContext(dict.fromkeys(ids, datetime(2026, 12, 9, tzinfo=UTC)), False))


def _ids(items: list[dict]) -> list[str]:
    return [item["source_job_id"] for item in items]


def test_missed_postings_are_collected_after_today(saramin):
    _know(saramin, "3")
    assert _ids(saramin.fetch_today()) == ["6", "4", "2"]


def test_todays_posting_is_refreshed_even_when_known(saramin):
    _know(saramin, "2", "3", "4", "6")
    assert _ids(saramin.fetch_today()) == ["6"]


def test_without_the_stored_list_only_today_is_collected(saramin):
    """무엇이 저장돼 있는지 모르면 최근 한 달 전부가 놓친 것으로 보인다."""
    assert _ids(saramin.fetch_today()) == ["6"]


def test_a_large_backlog_is_split_and_the_rest_is_reported(saramin, monkeypatch):
    monkeypatch.setattr(collector, "MAX_CATCH_UP", 1)
    _know(saramin)
    assert _ids(saramin.fetch_today()) == ["6", "4"]
    assert saramin.details.deferred == 2


def test_an_unreadable_application_url_keeps_the_rest_of_the_detail(monkeypatch):
    def broken(html, rec_idx):
        raise ItemDetailError(FailureKind.PERMANENT, "사람인 외부 지원 주소 오류")

    monkeypatch.setattr(client, "fetch_detail_raw", lambda _: "")
    monkeypatch.setattr(client, "fetch_body_raw", lambda _: "")
    monkeypatch.setattr(parser, "parse_homepage_url", lambda _: "https://company.example")
    monkeypatch.setattr(parser, "parse_application_url", broken)
    monkeypatch.setattr(parser, "parse_body", lambda _: {"detail_text": "본문"})
    subject = collector.SaraminCollector()
    [item] = subject._with_homepage([{"source_job_id": "9"}])
    assert item["homepage_url"] == "https://company.example"
    assert item["detail_text"] == "본문"
    # 지원 주소가 없다고 확인한 것이 아니므로 값을 비워 두지 않고 필드를 남기지 않는다.
    assert "application_url" not in item
    outcome = subject._build_outcome([item])
    assert [failure.native_id for failure in outcome.failed] == ["9"]
    assert outcome.status == "PARTIAL"
