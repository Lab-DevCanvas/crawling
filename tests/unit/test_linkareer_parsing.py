"""
링커리어 collector의 `_parse_list`/`_parse_detail` 순수 파싱 함수 회귀 테스트.

역할/범위: 실제 사이트에 네트워크 요청을 하지 않는다 — `tests/fixtures/linkareer_list.html`,
`tests/fixtures/linkareer_detail.html`(2026-08-26 실제 응답 저장)을 읽어 파싱 결과만 검증한다.
"""

from pathlib import Path

from src.collectors.contest.linkareer.linkareer import LinkareerCollector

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
    assert first["period_status"] in {"ongoing", "upcoming", "always_open", "unknown", "expired"}


def test_parse_detail_extracts_fields():
    html = (_FIXTURES / "linkareer_detail.html").read_text(encoding="utf-8")
    detail = LinkareerCollector._parse_detail(html)

    assert "period_status" in detail
    assert "categories" in detail
    assert "manager_email" in detail


def test_parse_detail_returns_empty_dict_on_missing_next_data():
    assert LinkareerCollector._parse_detail("<html><body>no data here</body></html>") == {}
