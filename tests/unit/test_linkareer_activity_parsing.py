"""
linkareer_activity `_parse_list`/`_parse_detail` fixture 회귀 테스트. 네트워크 호출 없음
(tests/fixtures/linkareer_activity_list.html·linkareer_activity_detail.html만 사용).
"""

import os

from src.collectors.activity.linkareer.linkareer_activity import LinkareerActivityCollector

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
    assert first["period_status"] in {"ongoing", "upcoming", "always_open", "unknown", "expired"}


def test_parse_detail_extracts_fields():
    html = _read("linkareer_activity_detail.html")
    result = LinkareerActivityCollector()._parse_detail(html)

    assert "period_status" in result
    assert result["period_status"] in {"ongoing", "upcoming", "always_open", "unknown", "expired"}
    for key in ("categories", "targets", "benefits", "regions", "homepage_url"):
        assert key in result
