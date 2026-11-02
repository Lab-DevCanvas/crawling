"""
캠퍼스픽 collector의 `_parse_list`/`_parse_detail` 순수 파싱 함수 회귀 테스트.

역할/범위: 실제 사이트에 네트워크 요청을 하지 않는다 — `tests/fixtures/campuspick_list.html`,
`tests/fixtures/campuspick_detail.html`(2026-08-26 실제 응답 저장)을 읽어 파싱 결과만 검증한다.
"""

from pathlib import Path

import pytest

from src.collectors.contest.campuspick.campuspick import CampuspickCollector
from src.shared.errors.collection import ItemDetailError

_FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_parse_list_extracts_items():
    html = (_FIXTURES / "campuspick_list.html").read_text(encoding="utf-8")
    items = CampuspickCollector._parse_list(html)

    assert items
    first = items[0]
    assert first["source"] == "campuspick"
    assert first["contest_id"]
    assert first["title"]


def test_parse_detail_extracts_fields():
    html = (_FIXTURES / "campuspick_detail.html").read_text(encoding="utf-8")
    detail = CampuspickCollector._parse_detail(html)

    assert "period_status" in detail
    assert "detail_text" in detail


def test_parse_detail_raises_on_missing_initial_state():
    """구조가 바뀐 페이지를 "기간 미상"으로 저장하면 그 항목은 빈 채로 남는다."""
    with pytest.raises(ItemDetailError):
        CampuspickCollector._parse_detail("<html><body>no data here</body></html>")
