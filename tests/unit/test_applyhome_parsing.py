"""
청약홈 collector의 `_parse_list` 순수 파싱 함수 회귀 테스트.

역할/범위: 실제 사이트에 네트워크 요청을 하지 않는다 — `tests/fixtures/applyhome_list.html`
(2026-10-03 실제 응답 저장)을 읽어 파싱 결과만 검증한다. 판정 기준일은 fixture보다 과거로
고정(monkeypatch)한다 — 저장된 공고의 청약기간이 그 기준일보다 뒤라 판정이 시간이 지나도
뒤집히지 않는다. `_parse_list`는 마감 여부로 걸러내지 않으므로(쪽 넘김을 멈출 시점을 호출부가
판단한다) 필터링은 여기서 검증하지 않는다.
"""

from datetime import date
from pathlib import Path

import pytest

from src.collectors.housing.applyhome import applyhome
from src.collectors.housing.applyhome.applyhome import ApplyhomeCollector

_FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
_BASELINE = date(2026, 1, 1)


@pytest.fixture
def items(monkeypatch):
    monkeypatch.setattr(applyhome, "today_kst", lambda: _BASELINE)
    html = (_FIXTURES / "applyhome_list.html").read_text(encoding="utf-8")
    return ApplyhomeCollector._parse_list(html)


def test_parse_list_extracts_every_row(items):
    assert len(items) == 10
    assert all(item["source"] == "applyhome" for item in items)


def test_parse_list_fills_listing_fields(items):
    first = items[0]
    assert first["pblanc_no"] == "2026000498"
    assert first["title"] == "천안 아이파크 시티 2단지(2회차)"
    assert first["region"] == "충남"
    assert first["house_kind"] == "민영"
    assert first["supply_type"] == "분양주택"
    assert first["constructor"] == "아이파크현대산업개발 주식회사"
    assert first["notice_date"] == "2026-10-02"
    assert first["winner_announce_date"] == "2026-10-20"


def test_parse_list_strips_phone_display_symbols(items):
    assert items[0]["contact"] == "1551-6013"


def test_parse_list_builds_detail_url_from_the_notice_number(items):
    """목록의 링크는 스크립트로 열리므로 공고번호로 만든 상세 주소를 넣는다."""
    assert items[0]["detail_url"] == (
        "https://www.applyhome.co.kr/ai/aia/selectAPTLttotPblancDetail.do"
        "?houseManageNo=2026000498&pblancNo=2026000498"
    )


def test_detail_url_is_empty_without_a_notice_number():
    assert applyhome.detail_url(None) is None
    assert applyhome.detail_url(" ") is None


def test_parse_list_judges_period_from_application_period(items):
    first = items[0]
    assert first["raw_period_text"] == "2026-10-12 ~ 2026-10-14"
    assert first["period_start"] == "2026-10-12"
    assert first["period_end"] == "2026-10-14"
    assert first["period_basis"] == "end_date"
    assert first["period_status"] == "ongoing"


def test_parse_list_gives_every_row_a_native_id(items):
    """공고번호가 dedup 키라서 비어 있으면 안 되고, 한 쪽 안에서 겹쳐도 안 된다."""
    numbers = [item["pblanc_no"] for item in items]
    assert all(numbers)
    assert len(set(numbers)) == len(numbers)


def test_parse_list_raises_on_missing_rows():
    with pytest.raises(RuntimeError):
        ApplyhomeCollector._parse_list("<html><body>empty</body></html>")


# ── 쪽 넘김 오케스트레이션 ───────────────────────────────────────


def _collector_over_fixture(monkeypatch, pages: int):
    """목록 요청을 fixture로 바꿔치기한다. `pages`쪽까지는 같은 fixture를, 그 뒤로는 공고가 전부
    마감된 쪽을 돌려준다 — 쪽 넘김이 어디서 멈추는지 보기 위함이다."""
    monkeypatch.setattr(applyhome, "today_kst", lambda: _BASELINE)
    html = (_FIXTURES / "applyhome_list.html").read_text(encoding="utf-8")
    expired = html.replace("2026-", "2020-").replace("2025-", "2020-")
    requested: list[int] = []

    def fetch_list_raw(self, page_index: int) -> str:
        requested.append(page_index)
        return html if page_index <= pages else expired

    monkeypatch.setattr(ApplyhomeCollector, "_fetch_list_raw", fetch_list_raw)
    return ApplyhomeCollector(), requested


def test_fetch_today_reads_only_the_first_page(monkeypatch):
    collector, requested = _collector_over_fixture(monkeypatch, pages=3)
    items = collector.fetch_today()

    assert requested == [1]
    assert len(items) == 10


def test_fetch_all_stops_at_the_first_fully_expired_page(monkeypatch):
    collector, requested = _collector_over_fixture(monkeypatch, pages=2)
    items = collector.fetch_all()

    assert requested == [1, 2, 3]
    assert len(items) == 20
    assert all(item["period_status"] != "expired" for item in items)


def test_fetch_all_respects_the_page_limit(monkeypatch):
    collector, requested = _collector_over_fixture(monkeypatch, pages=99)
    collector.fetch_all()

    assert requested == list(range(1, applyhome._MAX_PAGES + 1))
