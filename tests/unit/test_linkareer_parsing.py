"""
링커리어 collector의 `_parse_list`/`_parse_detail` 순수 파싱 함수 회귀 테스트.

역할/범위: 실제 사이트에 네트워크 요청을 하지 않는다 — `tests/fixtures/linkareer_list.html`,
`tests/fixtures/linkareer_detail.html`(2026-08-26 실제 응답 저장)을 읽어 파싱 결과만 검증한다.
"""

import datetime
import json
from pathlib import Path

import pytest

import src.collectors.contest.linkareer.linkareer as collector_module
from src.collectors.contest.linkareer.linkareer import LinkareerCollector
from src.shared.errors.collection import ItemDetailError

#: 픽스처를 저장한 시점. 기간 판정은 "오늘"에 달렸으므로 그 날로 고정한다 — 고정하지 않으면
#: 저장된 공고의 마감일이 지나는 순간 아무도 건드리지 않은 테스트가 깨진다.
_BASELINE = datetime.date(2026, 8, 26)


@pytest.fixture(autouse=True)
def frozen_today(monkeypatch):
    monkeypatch.setattr(collector_module, "today_kst", lambda: _BASELINE)


_FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_parse_list_extracts_items():
    html = (_FIXTURES / "linkareer_list.html").read_text(encoding="utf-8")
    items = LinkareerCollector._parse_list(html)

    assert items
    first = items[0]
    assert first["source"] == "linkareer"
    assert first["activity_id"]
    assert first["title"]
    assert first["detail_url"] == f"https://linkareer.com/activity/{first['activity_id']}"
    assert first["period_status"] == "ongoing"
    assert first["period_end"] == "2026-09-20"


def test_parse_detail_extracts_fields(monkeypatch):
    monkeypatch.setattr(collector_module, "today_kst", lambda: datetime.date(2026, 10, 30))
    html = (_FIXTURES / "linkareer_detail.html").read_text(encoding="utf-8")
    detail = LinkareerCollector._parse_detail(html, "360881")

    assert detail["period_status"] == "ongoing"
    assert detail["period_end"] == "2026-11-15"
    assert detail["categories"] == ["학술"]
    assert detail["targets"] == ["대학생", "직장인/일반인"]
    assert detail["benefits"]
    assert "manager_email" in detail


def test_parse_detail_raises_on_missing_next_data():
    with pytest.raises(ItemDetailError):
        LinkareerCollector._parse_detail("<html><body>no data here</body></html>", "360881")


def test_parse_detail_raises_when_the_activity_is_not_in_the_state():
    html = (_FIXTURES / "linkareer_detail.html").read_text(encoding="utf-8")
    with pytest.raises(ItemDetailError):
        LinkareerCollector._parse_detail(html, "999")


def test_inline_region_objects_are_read_like_references():
    """지역은 참조가 아니라 객체로 온다. 놓치면 지역 필터에 공고가 잡히지 않는다."""
    from src.collectors.linkareer_detail import parse_activity

    state = {
        "Activity:1": {
            "regions": [{"__typename": "Region", "id": "3", "name": "부산"}],
            "benefits": [{"__ref": "Benefit:1"}],
        },
        "Benefit:1": {"name": "활동비"},
    }
    html = (
        '<script id="__NEXT_DATA__" type="application/json">'
        + json.dumps({"props": {"pageProps": {"__APOLLO_STATE__": state}}})
        + "</script>"
    )

    activity = parse_activity(html, "1")

    assert activity["regions"] == ["부산"]
    assert activity["benefits"] == ["활동비"]


def test_apollo_uses_only_requested_activity_and_resolves_its_fields():
    import json

    cache = {
        "Activity:1": {"id": "1", "detailText": {"__ref": "Text:1"}},
        "Activity:2": {
            "id": "2",
            "detailText": {"__ref": "Text:2"},
            "categories": [{"__ref": "Category:1"}],
        },
        "Text:1": {"text": "다른 공고"},
        "Text:2": {"text": "<p>본선 <b>장소</b>: 서울</p><p>예선<br>온라인</p>"},
        "Category:1": {"name": "디자인"},
    }
    payload = json.dumps({"props": {"pageProps": {"__APOLLO_STATE__": cache}}})
    html = f'<script id="__NEXT_DATA__" type="application/json">{payload}</script>'
    result = LinkareerCollector._parse_detail(html, "2")
    assert result["categories"] == ["디자인"]
    assert result["detail_text"] == "본선 장소: 서울\n예선\n온라인"
    with pytest.raises(ItemDetailError):
        LinkareerCollector._parse_detail(html, "3")
