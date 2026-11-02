"""
LH 청약플러스 collector의 순수 파싱(`parser.py`)과 오케스트레이션(`collector.py`) 회귀 테스트.

역할/범위: 실제 사이트에 네트워크 요청을 하지 않는다 — `tests/fixtures/lh_apply_list.html`과
`tests/fixtures/lh_apply_detail.html`(둘 다 2026-10-03 실제 응답 저장)을 읽어 파싱 결과를
검증하고, 오케스트레이션은 `client` 호출을 fixture로 바꿔치기해 확인한다. 기간 판정은 수집
시점의 오늘에 달렸으므로 오늘 기준 상대 날짜로만 단언한다.
"""

from datetime import date
from pathlib import Path

import pytest

from src.collectors.housing.lh_apply import client, collector, parser
from src.collectors.outcome import DetailTracker
from src.shared.errors.collection import FailureKind, ItemDetailError

_FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
_MENU_ID = "1026"
_MENU_LABEL = "임대주택 공고"
# fixture에 담긴 공고의 마감일보다 앞선 기준일 — 이 날짜로 고정하면 저장된 응답에 대한 기간
# 판정이 시간이 지나도 뒤집히지 않는다(오늘을 그대로 쓰면 마감일이 지나는 순간 깨진다).
_BASELINE = date(2026, 1, 1)


def _fixture(name: str) -> str:
    return (_FIXTURES / name).read_text(encoding="utf-8")


@pytest.fixture
def listed():
    return parser.parse_list(
        _fixture("lh_apply_list.html"), menu_id=_MENU_ID, menu_label=_MENU_LABEL
    )


# ── 목록 파싱 ────────────────────────────────────────────────────


def test_parse_list_extracts_every_notice(listed):
    assert len(listed) == 50
    assert all(item["notice_board"] == _MENU_LABEL for item in listed)


def test_parse_list_fills_listing_fields(listed):
    first = listed[0]
    assert first["pan_id"] == "2015122300020842"
    assert first["notice_type"] == "매입임대"
    assert first["region"] == "제주특별자치도"
    assert first["posted_date"] == "2026.10.02"
    assert first["deadline"] == "2026.10.15"
    assert first["status"] == "공고중"
    assert first["view_count"] == "4,163"


def test_parse_list_strips_new_badge_from_title(listed):
    """제목에 "1일전" 같은 신규 표시가 덧붙어 있어 공고명만 남아야 한다."""
    assert listed[0]["title"] == "[제주지역본부-제주시] 청년 매입임대주택 예비입주자 모집 공고"
    assert all("일전" not in item["title"] for item in listed)


def test_parse_list_keeps_detail_request_params(listed):
    """상세는 공고 ID와 유형 코드 3종으로 열린다 — 파서는 URL을 만들지 않고 값만 넘긴다."""
    assert listed[0]["detail_params"] == {
        "panId": "2015122300020842",
        "ccrCnntSysDsCd": "03",
        "uppAisTpCd": "13",
        "aisTpCd": "26",
    }


def test_parse_list_gives_every_notice_a_native_id(listed):
    ids = [item["pan_id"] for item in listed]
    assert all(ids)
    assert len(set(ids)) == len(ids)


def test_parse_list_raises_when_the_page_has_no_table():
    with pytest.raises(RuntimeError):
        parser.parse_list("<html><body>empty</body></html>", menu_id=_MENU_ID, menu_label="x")


# ── 상세 파싱 ────────────────────────────────────────────────────


def test_parse_detail_extracts_house_types():
    house_types = parser.parse_detail(_fixture("lh_apply_detail.html"))["house_types"]
    assert len(house_types) == 5
    assert house_types[0] == {
        "house_type": "29A",
        "exclusive_area": "29.23",
        "household_count": "32",
        "supply_count": "15",
        "deposit": "공고문 확인",
        "monthly_rent": "공고문 확인",
        "internet_apply": "-",
    }


def test_parse_detail_does_not_mistake_the_guide_column_for_the_house_type():
    """주택형별 표에는 "주택형"과 "주택형안내" 열이 함께 있다 — 앞 열을 써야 한다."""
    house_types = parser.parse_detail(_fixture("lh_apply_detail.html"))["house_types"]
    assert all(item["house_type"] != "상세보기" for item in house_types)


def test_parse_house_types_is_empty_when_the_page_has_no_such_table():
    """주택형별 표가 없는 문서에서는 빈 목록이어야 한다 — 유형에 따라 표가 아예 없는 공고가 있다."""
    assert parser.parse_house_types(_fixture("lh_apply_list.html")) == []


def test_parse_detail_keeps_only_downloadable_attachments():
    """바로보기·점자뷰어 링크는 파일을 내려주지 않으므로 첨부파일 목록에 들어가지 않는다."""
    attachments = parser.parse_detail(_fixture("lh_apply_detail.html"))["attachments"]
    assert len(attachments) == 3
    assert attachments[0]["file_id"] == "68195751"
    assert attachments[0]["file_name"].endswith(".hwpx")


def test_parse_attachments_is_empty_without_the_attachment_block():
    assert parser.parse_attachments(_fixture("lh_apply_list.html")) == []


# ── 오케스트레이션 ───────────────────────────────────────────────


def _stub_client(monkeypatch, *, detail_html: str | None = None):
    """목록은 1쪽만, 상세는 fixture 하나로 고정한다(상세를 None으로 주면 조회가 실패한다)."""

    def fetch_list_raw(menu_id: str, curr_page: int) -> str:
        if curr_page > 1:
            return _fixture("lh_apply_list.html").replace("wrtancInfoBtn", "none")
        return _fixture("lh_apply_list.html")

    def fetch_detail_raw(menu_id: str, detail_params: dict) -> str:
        if detail_html is None:
            raise ItemDetailError(FailureKind.TRANSIENT, "상세 조회 실패")
        return detail_html

    monkeypatch.setattr(client, "fetch_list_raw", fetch_list_raw)
    monkeypatch.setattr(client, "fetch_detail_raw", fetch_detail_raw)
    monkeypatch.setattr(client, "MENUS", {_MENU_ID: _MENU_LABEL})
    monkeypatch.setattr(collector, "today_kst", lambda: _BASELINE)


def test_crawl_merges_detail_into_the_listing(monkeypatch):
    _stub_client(monkeypatch, detail_html=_fixture("lh_apply_detail.html"))
    items = collector.crawl_lh_apply(DetailTracker("lh_apply"))

    assert items
    first = items[0]
    assert first["source"] == "lh_apply"
    assert first["detail_url"].startswith(client.DETAIL_URL)
    assert f"panId={first['pan_id']}" in first["detail_url"]
    assert first["house_types"]
    assert first["attachments"][0]["url"] == f"{client.FILE_URL}?fileid=68195751"
    # 상세 요청 파라미터는 raw에 남기지 않는다 — detail_url이 그 값을 모두 담고 있다.
    assert "detail_params" not in first


def test_crawl_judges_period_from_posted_and_deadline_dates(monkeypatch):
    _stub_client(monkeypatch, detail_html=_fixture("lh_apply_detail.html"))
    items = collector.crawl_lh_apply(DetailTracker("lh_apply"))

    first = items[0]
    assert first["raw_period_text"] == "2026.10.02 ~ 2026.10.15"
    assert first["period_start"] == "2026-10-02"
    assert first["period_end"] == "2026-10-15"
    # 저장되는 것은 마감되지 않은 공고뿐이다.
    assert all(item["period_status"] != "expired" for item in items)


def test_crawl_excludes_the_notice_when_its_detail_request_fails(monkeypatch):
    """공고 하나의 상세 오류로 그날 수집 전체를 잃지 않는다 — 그 공고만 빠지고 기록된다."""
    _stub_client(monkeypatch, detail_html=None)
    tracker = DetailTracker("lh_apply")

    assert collector.crawl_lh_apply(tracker) == []
    assert tracker.failed
    assert tracker.failed[0].kind == FailureKind.TRANSIENT


def test_collector_satisfies_the_base_contract(monkeypatch):
    _stub_client(monkeypatch, detail_html=_fixture("lh_apply_detail.html"))
    instance = collector.LhApplyCollector()

    assert instance.source == "lh_apply"
    assert instance.fetch_all() == instance.fetch_today()
