"""
올콘 collector의 `_parse_list`/`_parse_detail` 순수 파싱 함수 회귀 테스트.

역할/범위: 실제 사이트에 네트워크 요청을 하지 않는다 — `tests/fixtures/allcon_list.json`,
`tests/fixtures/allcon_detail.html`(2026-08-26 실제 응답 저장)을 읽어 파싱 결과만 검증한다.
"""

import datetime
from pathlib import Path

import pytest

import src.collectors.contest.allcon.allcon as collector_module
from src.collectors.contest.allcon.allcon import AllconCollector

#: 픽스처를 저장한 시점. 기간 판정은 "오늘"에 달렸으므로 그 날로 고정한다 — 고정하지 않으면
#: 저장된 공고의 마감일이 지나는 순간 아무도 건드리지 않은 테스트가 깨진다.
_BASELINE = datetime.date(2026, 8, 26)


@pytest.fixture(autouse=True)
def frozen_today(monkeypatch):
    monkeypatch.setattr(collector_module, "today_kst", lambda: _BASELINE)


_FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_parse_list_extracts_items():
    raw_json = (_FIXTURES / "allcon_list.json").read_text(encoding="utf-8")
    items = AllconCollector._parse_list(raw_json)

    assert items
    first = items[0]
    assert first["source"] == "allcon"
    assert first["contest_id"]
    assert first["title"]
    # 목록에는 날짜가 없고 상태와 D-day 문구만 있다 — 그래서 목록만으로는 판정할 수
    # 없고 상세를 봐야 한다. 전체 열거형 집합과 비교하던 예전 단언은 무엇이 와도 참이었다.
    assert first["period_status"] == "unknown"
    assert first["period_basis"] == "list_status_text"


def test_list_badges_and_countdown_stay_out_of_the_values():
    """목록의 "새글" 배지가 제목에 붙거나, D-day 때문에 같은 공고가 날마다 달라지지 않는다."""
    items = AllconCollector._parse_list(
        (_FIXTURES / "allcon_list.json").read_text(encoding="utf-8")
    )
    assert "2026 재생에너지의 날 기념 AI 숏폼 공모전" in [item["title"] for item in items]
    assert not [item["title"] for item in items if "새글" in item["title"]]
    assert {item["status"] for item in items} <= {"접수중", "접수예정", "마감"}


def test_parse_detail_extracts_fields():
    html = (_FIXTURES / "allcon_detail.html").read_text(encoding="utf-8")
    detail = AllconCollector._parse_detail(html)

    assert "period_status" in detail
    assert "host" in detail
    assert "award" in detail


def test_body_omits_surrounding_page_and_executable_text():
    table = "<table><tr><th class='title_host'>주최</th><td>기관</td></tr></table>"
    html = (
        table
        + "<aside>기관 주소</aside><div id='contest_body'><p>본선: 서울</p><script>ignore</script></div>"
    )
    assert AllconCollector._parse_detail(html)["detail_text"] == "본선: 서울"
    assert AllconCollector._parse_detail(table + "<aside>기관 주소</aside>")["detail_text"] is None
