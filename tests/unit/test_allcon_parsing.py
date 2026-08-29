"""
올콘 collector의 `_parse_list`/`_parse_detail` 순수 파싱 함수 회귀 테스트.

역할/범위: 실제 사이트에 네트워크 요청을 하지 않는다 — `tests/fixtures/allcon_list.json`,
`tests/fixtures/allcon_detail.html`(2026-08-26 실제 응답 저장)을 읽어 파싱 결과만 검증한다.
"""

from pathlib import Path

from src.collectors.contest.allcon.allcon import AllconCollector

_FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_parse_list_extracts_items():
    raw_json = (_FIXTURES / "allcon_list.json").read_text(encoding="utf-8")
    items = AllconCollector._parse_list(raw_json)

    assert items
    first = items[0]
    assert first["source"] == "allcon"
    assert first["contest_id"]
    assert first["title"]
    assert first["period_status"] in {"ongoing", "upcoming", "always_open", "unknown", "expired"}


def test_parse_detail_extracts_fields():
    html = (_FIXTURES / "allcon_detail.html").read_text(encoding="utf-8")
    detail = AllconCollector._parse_detail(html)

    assert "period_status" in detail
    assert "host" in detail
    assert "award" in detail
