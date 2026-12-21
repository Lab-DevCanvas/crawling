"""
linkareer_activity `_parse_list`/`_parse_detail` fixture 회귀 테스트. 네트워크 호출 없음
(tests/fixtures/linkareer_activity_list.html·linkareer_activity_detail.html만 사용).
"""

import datetime
import json
import os

import httpx
import pytest

import src.collectors.activity.linkareer.linkareer_activity as collector_module
from src.collectors.activity.linkareer.linkareer_activity import LinkareerActivityCollector
from src.collectors.outcome import CollectorContext
from src.shared.errors.collection import FailureKind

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


def test_parse_list_extracts_items_with_sub_category():
    html = _read("linkareer_activity_list.html")
    items = LinkareerActivityCollector()._parse_list(html, "activity")

    assert len(items) > 0
    first = items[0]
    assert first["source"] == "linkareer_activity"
    assert first["sub_category"] == "activity"
    assert first["activity_id"]
    assert first["title"]
    assert first["detail_url"] == f"https://linkareer.com/activity/{first['activity_id']}"
    assert first["period_status"] == "ongoing"
    assert first["period_end"] == "2026-08-31"


def test_parse_detail_extracts_fields(monkeypatch):
    monkeypatch.setattr(collector_module, "today_kst", lambda: datetime.date(2026, 10, 30))
    html = _read("linkareer_activity_detail.html")
    result = LinkareerActivityCollector()._parse_detail(html, "360881")

    assert result["period_status"] == "ongoing"
    assert result["period_end"] == "2026-11-15"
    assert result["detail_text"] is None
    assert result["categories"] == ["학술"]
    assert result["targets"] == ["대학생", "직장인/일반인"]
    for key in ("benefits", "regions", "homepage_url"):
        assert key in result


@pytest.mark.parametrize("referenced", [True, False])
def test_detail_body_preserves_paragraphs_and_inline_text(referenced):
    import json

    from bs4 import BeautifulSoup

    soup = BeautifulSoup(_read("linkareer_activity_detail.html"), "html.parser")
    payload = json.loads(soup.find("script").string)
    state = payload["props"]["pageProps"]["__APOLLO_STATE__"]
    body = "<p>대학<strong>생</strong> 모집</p><p>지원방법<br>온라인 접수</p>"
    state["Activity:360881"]["detailText"] = {"__ref": "Text:1"} if referenced else body
    state["Text:1"] = {"text": body}
    html = '<script id="__NEXT_DATA__">' + json.dumps(payload) + "</script>"
    assert (
        LinkareerActivityCollector()._parse_detail(html, "360881")["detail_text"]
        == "대학생 모집\n지원방법\n온라인 접수"
    )


def _mixed_list(
    types: list[int], *, key: str = 'activities({"filterBy":{"status":"OPEN"}})'
) -> str:
    """조회 조건에 유형이 없고 다른 유형이 섞인 목록 — 사이트가 2026-11-25부터 주는 모양."""
    state = {
        "ROOT_QUERY": {key: {"nodes": [{"__ref": f"Activity:{i}"} for i in range(len(types))]}},
        **{
            f"Activity:{i}": {"id": str(i), "title": f"공고 {i}", "activityTypeID": one}
            for i, one in enumerate(types)
        },
    }
    payload = {"props": {"pageProps": {"__APOLLO_STATE__": state}}}
    return f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(payload)}</script>'


def test_a_list_whose_query_shape_changed_is_still_read_by_type():
    items = LinkareerActivityCollector()._parse_list(_mixed_list([1, 6, 1]), "activity")

    assert [one["activity_id"] for one in items] == ["0", "2"]


@pytest.mark.parametrize(
    "html",
    [_mixed_list([99, 99]), _mixed_list([1], key="somethingElse()"), "<html></html>"],
    ids=["유형이 하나도 없음", "목록 조회가 없음", "데이터가 없음"],
)
def test_an_unreadable_list_is_reported_as_a_quality_problem(html, monkeypatch):
    """구조가 바뀐 목록은 고칠 때까지 매 회차 빠진다 — 일시적 실패로 세면 아무도 모른다."""
    collector = LinkareerActivityCollector()
    monkeypatch.setattr(collector, "_fetch_list_raw", lambda slug, page=1: html)

    assert collector.run() == []

    assert {one.kind for one in collector.outcome.failed} == {FailureKind.PERMANENT}
    assert len(collector.outcome.notes) == len(collector_module.SUB_CATEGORIES)


def test_a_connection_failure_is_not_a_quality_problem(monkeypatch):
    collector = LinkareerActivityCollector()

    def cut(slug, page=1):
        raise httpx.ConnectError("끊김")

    monkeypatch.setattr(collector, "_fetch_list_raw", cut)
    collector.run()

    assert {one.kind for one in collector.outcome.failed} == {FailureKind.TRANSIENT}
    assert collector.outcome.notes == []


class _Pages:
    """쪽마다 다른 공고를 주는 목록. 무엇을 요청했는지 센다."""

    def __init__(self, pages: list[list[str]]):
        self.pages = pages
        self.asked: list[int] = []

    def __call__(self, sub_category: str, page: int = 1) -> list[dict]:
        self.asked.append(page)
        ids = self.pages[page - 1] if page <= len(self.pages) else []
        return [{"activity_id": one, "period_status": "ongoing"} for one in ids]


@pytest.fixture
def one_list(monkeypatch):
    monkeypatch.setattr(collector_module, "SUB_CATEGORIES", ("activity",))
    monkeypatch.setattr(collector_module.time, "sleep", lambda _: None)

    def build(pages, known=()):
        collector = LinkareerActivityCollector()
        collector.prepare(CollectorContext(dict.fromkeys(known), quota_exhausted_today=False))
        monkeypatch.setattr(collector, "_fetch_list", lister := _Pages(pages))
        monkeypatch.setattr(collector, "_fetch_detail", lambda item: {})
        return collector, lister

    return build


def test_paging_stops_at_the_first_page_without_new_postings(one_list):
    collector, lister = one_list([["9", "8"], ["7", "6"], ["6", "5"], ["4"]], known=("6", "5"))

    items = collector.run()

    assert [one["activity_id"] for one in items] == ["9", "8", "7"]
    assert lister.asked == [1, 2, 3]


def test_the_first_page_is_refreshed_even_when_everything_is_known(one_list):
    collector, lister = one_list([["2", "1"], ["0"]], known=("2", "1"))

    assert [one["activity_id"] for one in collector.run()] == ["2", "1"]
    assert lister.asked == [1]


def test_a_round_never_pages_past_its_limit(one_list):
    collector, lister = one_list([[str(i)] for i in range(50)])

    collector.run()

    assert lister.asked == list(range(1, collector_module.MAX_PAGES + 1))


def test_fetch_all_walks_to_the_end_and_returns_only_what_is_missing(one_list):
    collector, lister = one_list([["3"], ["2"], ["1"]], known=("3", "2"))

    assert [one["activity_id"] for one in collector.run(mode="all")] == ["1"]
    assert lister.asked == [1, 2, 3, 4]


def test_a_later_page_with_only_other_kinds_is_the_end_of_the_list():
    """목록 뒤쪽에는 다른 유형의 광고만 남는다. 첫 쪽이 그러면 구조가 바뀐 것이다."""
    html = _mixed_list([6, 6])

    assert LinkareerActivityCollector()._parse_list(html, "activity", 35) == []
    with pytest.raises(RuntimeError):
        LinkareerActivityCollector()._parse_list(html, "activity")
