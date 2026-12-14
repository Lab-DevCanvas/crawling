"""
YouthcenterCollector._parse_page/_parse_policy 회귀 테스트.

fixture(tests/fixtures/youthcenter_list.json)만 사용한다 — 네트워크 호출 없음.

기간 판정을 단언하는 테스트는 **"오늘"을 픽스처 기준일로 고정**한다. 저장된 응답의 종료일은
고정값이라, 그 날이 지나면 같은 입력에 다른 판정이 나와 아무도 건드리지 않은 테스트가 깨진다
(이 저장소에서 실제로 그렇게 깨진 적이 있다). 다른 수집기 테스트도 같은 방식을 쓴다.
"""

import datetime
import json
import os

import pytest

from src.collectors.government_policy.youthcenter import youthcenter as youthcenter_module
from src.collectors.government_policy.youthcenter.youthcenter import YouthcenterCollector

_FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")

#: 픽스처를 저장한 시점 근처의 날짜. 저장된 공고의 종료일(2026-11-16)보다 앞이라 "진행 중"이다.
_BASELINE = datetime.date(2026, 8, 26)


@pytest.fixture
def frozen_today(monkeypatch):
    """기간 판정이 보는 "오늘"을 픽스처 기준일로 고정한다."""
    monkeypatch.setattr(youthcenter_module, "today_kst", lambda: _BASELINE)


def _read_fixture(name: str) -> str:
    with open(os.path.join(_FIXTURES, name), encoding="utf-8") as f:
        return f.read()


def test_parse_page_extracts_items_and_total_count():
    raw_json = _read_fixture("youthcenter_list.json")

    items, total_count = YouthcenterCollector._parse_page(raw_json)

    assert total_count == 2730
    assert len(items) == 5
    first = items[0]
    assert first["source"] == "youthcenter"
    assert first["policy_id"] == "20260824005400113351"
    assert first["title"] == "희망사다리 장학사업(Ⅰ,Ⅱ유형)"
    assert first["supervising_org"] == "한국장학재단"


def test_parse_page_raises_on_error_result_code():
    error_json = json.dumps({"resultCode": 400, "resultMessage": "INVALID_KEY"})

    try:
        YouthcenterCollector._parse_page(error_json)
        raise AssertionError("RuntimeError를 기대했다")
    except RuntimeError as e:
        assert "INVALID_KEY" in str(e)


def test_parse_policy_judges_ongoing_period_from_biz_prd_dates(frozen_today):
    raw_json = _read_fixture("youthcenter_list.json")
    items, _ = YouthcenterCollector._parse_page(raw_json)

    # bizPrdBgngYmd=20260820, bizPrdEndYmd=20261116 — 종료일이 미래이므로 ongoing
    item = next(i for i in items if i["policy_id"] == "20260824005400213350")
    assert item["period_status"] == "ongoing"
    assert item["period_end"] == "2026-11-16"


def test_parse_policy_judges_always_open_from_etc_hint():
    raw_json = _read_fixture("youthcenter_list.json")
    items, _ = YouthcenterCollector._parse_page(raw_json)

    # bizPrdBgngYmd/EndYmd가 공백이고 bizPrdEtcCn="연중" → always_open
    item = next(i for i in items if i["policy_id"] == "20260824005400213349")
    assert item["period_status"] == "always_open"
    assert item["period_start"] is None
    assert item["period_end"] is None
    assert item["raw_period_text"] == "연중"


def test_parse_policy_maps_optional_fields_to_none_when_blank():
    raw_json = _read_fixture("youthcenter_list.json")
    items, _ = YouthcenterCollector._parse_page(raw_json)

    item = next(i for i in items if i["policy_id"] == "20260824005400213350")
    # aplyUrlAddr가 빈 문자열이면 None으로 정규화된다
    assert item["apply_url"] is None


@pytest.mark.parametrize("text", ["2026-01-01~2026-12-31", "2026-02-01 ~ 2026-12-31"])
def test_business_period_date_range_fallback(text, frozen_today):
    result = YouthcenterCollector._parse_policy(
        {"bizPrdBgngYmd": " ", "bizPrdEndYmd": "", "bizPrdEtcCn": text}
    )
    assert result["period_status"] == "ongoing"
    assert result["period_end"] == "2026-12-31"
    assert result["raw_period_text"] == text


@pytest.mark.parametrize(
    "text",
    ["학기중", "프로그램별 상이", "3개월", "※ 지원결정 : 2026. 9. 14.", "2026-12-31~2026-01-01"],
)
def test_business_period_ambiguous_text_stays_unknown(text, frozen_today):
    result = YouthcenterCollector._parse_policy({"bizPrdEtcCn": text})
    assert result["period_status"] == "unknown"


def test_explicit_business_dates_take_precedence(frozen_today):
    result = YouthcenterCollector._parse_policy(
        {
            "bizPrdBgngYmd": "20260801",
            "bizPrdEndYmd": "20260901",
            "bizPrdEtcCn": "2026-01-01~2026-12-31",
        }
    )
    assert result["period_end"] == "2026-09-01"
