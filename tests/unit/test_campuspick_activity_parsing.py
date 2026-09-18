"""
campuspick_activity `_parse_list`/`_parse_detail` fixture 회귀 테스트. 네트워크 호출 없음
(tests/fixtures/campuspick_activity_list.html·campuspick_activity_detail.html만 사용).
"""

import os

from src.collectors.activity.campuspick.campuspick_activity import CampuspickActivityCollector

_FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")


def _read(name: str) -> str:
    with open(os.path.join(_FIXTURES, name), encoding="utf-8") as f:
        return f.read()


def test_parse_list_extracts_items():
    html = _read("campuspick_activity_list.html")
    items = CampuspickActivityCollector()._parse_list(html)

    assert len(items) > 0
    first = items[0]
    assert first["source"] == "campuspick_activity"
    assert first["activity_id"]
    assert first["title"]
    assert (
        first["detail_url"] == f"https://www.campuspick.com/activity/view?id={first['activity_id']}"
    )


def test_parse_detail_extracts_fields():
    html = _read("campuspick_activity_detail.html")
    result = CampuspickActivityCollector()._parse_detail(html)

    assert "period_status" in result
    assert result["period_status"] in {"ongoing", "upcoming", "always_open", "unknown", "expired"}
    for key in ("detail_text", "homepage_url", "view_count", "created_at"):
        assert key in result
