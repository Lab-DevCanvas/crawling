"""
allforyoung `_parse_list`/`_parse_detail` fixture 회귀 테스트. 네트워크 호출 없음
(tests/fixtures/allforyoung_list.html·allforyoung_detail.html만 사용).
"""

import datetime
import os

import pytest

import src.collectors.activity.allforyoung.allforyoung as collector_module
from src.collectors.activity.allforyoung.allforyoung import AllforyoungCollector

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


def test_parse_list_extracts_items_and_excludes_ads():
    html = _read("allforyoung_list.html")
    items = AllforyoungCollector()._parse_list(html)

    assert len(items) > 0
    first = items[0]
    assert first["source"] == "allforyoung"
    assert first["post_id"]
    assert first["title"]
    assert first["detail_url"] == f"https://www.allforyoung.com/posts/{first['post_id']}"
    # 목록에는 날짜가 없고 D-day 문구만 있다 — 판정은 상세에서 이뤄진다.
    assert first["period_status"] == "unknown"


def test_parse_detail_extracts_fields():
    html = _read("allforyoung_list.html")
    post_id = AllforyoungCollector()._parse_list(html)[0]["post_id"]

    detail_html = _read("allforyoung_detail.html")
    result = AllforyoungCollector()._parse_detail(detail_html, post_id)

    assert "period_status" in result
    assert result["period_status"] == "ongoing"
    assert result["period_end"] == "2026-09-21"
    for key in ("apply_url", "description", "tags"):
        assert key in result
