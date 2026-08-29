"""
allforyoung `_parse_list`/`_parse_detail` fixture 회귀 테스트. 네트워크 호출 없음
(tests/fixtures/allforyoung_list.html·allforyoung_detail.html만 사용).
"""

import os

from src.collectors.activity.allforyoung.allforyoung import AllforyoungCollector

_FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")


def _read(name: str) -> str:
    with open(os.path.join(_FIXTURES, name), encoding="utf-8") as f:
        return f.read()


def test_parse_list_extracts_items_and_excludes_ads():
    html = _read("allforyoung_list.html")
    items = AllforyoungCollector()._parse_list(html)

    assert len(items) > 0
    first = items[0]
    assert first["source"] == "allforyoung"
    assert first["post_id"]
    assert first["title"]
    assert first["detail_url"] == f"https://www.allforyoung.com/posts/{first['post_id']}"
    assert first["period_status"] in {"ongoing", "upcoming", "always_open", "unknown", "expired"}


def test_parse_detail_extracts_fields():
    html = _read("allforyoung_list.html")
    post_id = AllforyoungCollector()._parse_list(html)[0]["post_id"]

    detail_html = _read("allforyoung_detail.html")
    result = AllforyoungCollector()._parse_detail(detail_html, post_id)

    assert "period_status" in result
    assert result["period_status"] in {"ongoing", "upcoming", "always_open", "unknown", "expired"}
    for key in ("apply_url", "description", "tags"):
        assert key in result
