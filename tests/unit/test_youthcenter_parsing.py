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

from src.collectors.government_policy.youthcenter import codes
from src.collectors.government_policy.youthcenter import youthcenter as youthcenter_module
from src.collectors.government_policy.youthcenter.youthcenter import YouthcenterCollector
from src.collectors.outcome import CollectorContext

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


def test_fixed_application_period_takes_precedence_over_the_business_period(frozen_today):
    items, _ = YouthcenterCollector._parse_page(_read_fixture("youthcenter_list.json"))

    # 사업기간은 11-16까지지만 신청은 09-18에 끝난다. 이용자에게 필요한 마감일은 신청 마감일이다.
    item = next(i for i in items if i["policy_id"] == "20260824005400213350")
    assert item["period_status"] == "ongoing"
    assert item["period_end"] == "2026-09-18"
    assert item["business_period_end"] == "20261116"


def _period(**fields) -> dict:
    return YouthcenterCollector._parse_policy(fields)


def test_always_open_policy_without_dates(frozen_today):
    item = _period(aplyPrdSeCd="0057002", bizPrdBgngYmd=" ", bizPrdEtcCn="연중")
    assert item["period_status"] == "always_open"
    assert item["period_end"] is None
    assert item["raw_period_text"] == "연중"


def test_closed_application_is_expired_even_while_the_business_continues(frozen_today):
    item = _period(aplyPrdSeCd="0057003", bizPrdBgngYmd="20260101", bizPrdEndYmd="20261231")
    assert item["period_status"] == "expired"
    assert item["period_end"] is None


@pytest.mark.parametrize(
    ("text", "status", "end"),
    [
        ("20260101 ~ 20260131\\N20260801 ~ 20260930", "ongoing", "2026-09-30"),
        ("20260101 ~ 20260131\\N20261001 ~ 20261031", "ongoing", "2026-10-31"),
        ("20260101 ~ 20260131\\N20260301 ~ 20260331", "expired", "2026-03-31"),
    ],
)
def test_several_application_rounds_pick_the_current_or_next_one(text, status, end, frozen_today):
    item = _period(aplyPrdSeCd="0057001", aplyYmd=text)
    assert (item["period_status"], item["period_end"]) == (status, end)


def test_every_api_key_is_declared_and_new_ones_are_reported():
    policies = json.loads(_read_fixture("youthcenter_list.json"))["result"]["youthPolicyList"]
    items = [YouthcenterCollector._parse_policy(p) for p in policies]
    collector = YouthcenterCollector("key")
    collector._report_unknown(policies, items)
    assert collector.details.notes == []

    changed = {**policies[0], "newField": "1", "schoolCd": "0049099"}
    collector._report_unknown([changed], [YouthcenterCollector._parse_policy(changed)])
    assert collector.details.notes == [
        "선언하지 않은 API 필드: newField",
        "코드표에 없는 코드: school_codes=0049099",
    ]


def test_daily_run_reads_every_page_and_keeps_closed_policies_already_stored(
    monkeypatch, frozen_today
):
    """첫 쪽만 읽으면 나머지 정책을 받지 못하고, 마감을 제외하면 저장된 문서가 모집 중으로 남는다."""
    pages = {
        1: [{"plcyNo": "1", "aplyPrdSeCd": "0057003"}, {"plcyNo": "2", "aplyPrdSeCd": "0057003"}],
        2: [{"plcyNo": "3", "aplyPrdSeCd": "0057002"}],
    }
    monkeypatch.setattr(youthcenter_module.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        YouthcenterCollector,
        "_fetch_page_raw",
        lambda self, page_num, page_size: json.dumps(
            {
                "resultCode": 200,
                "result": {"youthPolicyList": pages[page_num], "pagging": {"totCount": 3}},
            }
        ),
    )
    collector = YouthcenterCollector("key")
    collector.prepare(
        CollectorContext(
            last_collected={"1": datetime.datetime(2026, 8, 1, tzinfo=datetime.UTC)},
            quota_exhausted_today=False,
        )
    )
    assert [item["policy_id"] for item in collector.fetch_today()] == ["1", "3"]


def test_region_codes_are_read_by_province_and_collapse_to_nationwide():
    assert codes.region_codes("11110,11140,41111") == ["SEOUL", "GYEONGGI"]
    assert codes.region_codes("12210") == ["GWANGJU"]
    assert codes.region_codes("12110") == ["JEONNAM"]
    everywhere = ",".join(
        f"{sido}110" for sido in "11 26 27 28 30 31 36 41 43 44 47 48 50 51 52".split()
    )
    assert codes.region_codes(everywhere + ",12210,12110") == ["NATIONWIDE"]
    assert codes.region_codes(None) == []


def test_no_limit_code_is_not_a_restriction():
    assert codes.restrictions("school_codes", "0049010") == []
    assert codes.restrictions("school_codes", "0049005,0049006") == ["대학 재학", "대졸 예정"]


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


def test_the_keyword_order_does_not_depend_on_the_response():
    """API는 같은 정책의 키워드를 호출마다 다른 순서로 돌려준다."""
    sorted_list = youthcenter_module._sorted_list

    assert sorted_list("취업, 교육지원,대출") == sorted_list("대출,취업,교육지원")
    assert sorted_list(None) is None
