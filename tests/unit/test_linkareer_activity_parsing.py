"""
linkareer_activity `_parse_list`/`_parse_detail` fixture 회귀 테스트. 네트워크 호출 없음
(tests/fixtures/linkareer_activity_list.html·linkareer_activity_detail.html만 사용).
"""

import datetime
import os

import pytest

import src.collectors.activity.linkareer.linkareer_activity as collector_module
from src.collectors.activity.linkareer.linkareer_activity import LinkareerActivityCollector

#: 픽스처를 저장한 시점. 기간 판정은 "오늘"에 달렸으므로 그 날로 고정한다 — 고정하지 않으면
#: 저장된 공고의 마감일이 지나는 순간 아무도 건드리지 않은 테스트가 깨진다.
_BASELINE = datetime.date(2026, 8, 26)


@pytest.fixture(autouse=True)
def frozen_today(monkeypatch):
    monkeypatch.setattr(collector_module, "today_kst", lambda: _BASELINE)


_FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")


def _read(name: str) -> str:
    with open(os.path.join(_FIXTURES, name), encoding="utf-8") as f:
        return f.read()


def test_parse_list_extracts_items_with_sub_category():
    html = _read("linkareer_activity_list.html")
    items = LinkareerActivityCollector()._parse_list(html, "activity", "activity")

    assert len(items) > 0
    first = items[0]
    assert first["source"] == "linkareer_activity"
    assert first["sub_category"] == "activity"
    assert first["activity_id"]
    assert first["title"]
    assert first["detail_url"] == f"https://linkareer.com/activity/{first['activity_id']}"
    assert first["period_status"] == "ongoing"
    assert first["period_end"] == "2026-08-31"


def test_parse_detail_extracts_fields(monkeypatch):
    monkeypatch.setattr(collector_module, "today_kst", lambda: datetime.date(2026, 10, 30))
    html = _read("linkareer_activity_detail.html")
    result = LinkareerActivityCollector()._parse_detail(html, "360881")

    assert result["period_status"] == "ongoing"
    assert result["period_end"] == "2026-11-15"
    assert result["categories"] == ["학술"]
    assert result["targets"] == ["대학생", "직장인/일반인"]
    for key in ("benefits", "regions", "homepage_url"):
        assert key in result
