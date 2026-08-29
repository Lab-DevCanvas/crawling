"""
공공데이터포털 collector의 `_parse_list` 순수 파싱 함수 회귀 테스트.

역할/범위: 실제 사이트에 네트워크 요청을 하지 않는다 — `tests/fixtures/data_go_kr_list.html`
(2026-08-26 실제 응답 저장)을 읽어 파싱 결과만 검증한다. `_parse_list`는 마감(expired) 항목을
이미 걸러서 반환하므로, 결과에 남은 항목은 전부 expired가 아니어야 한다. 이 fixture는 "전체 이력
게시판"(docstring 참고) 특성상 저장 시점(2026-08-26) 기준으로는 모든 카드가 이미 expired라, 판정
기준일을 과거로 고정(monkeypatch)해 필터를 통과하는 항목이 있는 경로도 함께 검증한다.
"""

from datetime import date
from pathlib import Path

from src.collectors.contest.data_go_kr import data_go_kr
from src.collectors.contest.data_go_kr.data_go_kr import DataGoKrCollector

_FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_parse_list_extracts_items(monkeypatch):
    monkeypatch.setattr(data_go_kr, "today_kst", lambda: date(2026, 1, 1))
    html = (_FIXTURES / "data_go_kr_list.html").read_text(encoding="utf-8")
    items = DataGoKrCollector._parse_list(html)

    assert items
    first = items[0]
    assert first["source"] == "data_go_kr"
    assert first["title"]
    assert first["period_status"] != "expired"


def test_parse_list_raises_on_missing_cards():
    try:
        DataGoKrCollector._parse_list("<html><body>empty</body></html>")
    except RuntimeError:
        pass
    else:
        raise AssertionError("expected RuntimeError when .item cards are missing")
