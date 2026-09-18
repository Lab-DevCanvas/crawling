"""
YouthcenterCollector._parse_page/_parse_policy 회귀 테스트.

fixture(tests/fixtures/youthcenter_list.json)만 사용한다 — 네트워크 호출 없음.
"""

import json
import os

from src.collectors.government_policy.youthcenter.youthcenter import YouthcenterCollector

_FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")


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


def test_parse_policy_judges_ongoing_period_from_biz_prd_dates():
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
