"""
BokjiroCollector._parse_page/_parse_detail 회귀 테스트.

fixture(tests/fixtures/bokjiro_list.xml, bokjiro_detail.xml)만 사용한다 — 네트워크 호출 없음.
"""

import os

import pytest

from src.collectors.government_policy.bokjiro.bokjiro import BokjiroCollector
from src.shared.errors.collection import FailureKind, ItemDetailError

_FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")


def _read_fixture(name: str) -> str:
    with open(os.path.join(_FIXTURES, name), encoding="utf-8") as f:
        return f.read()


def test_parse_page_extracts_items_and_total_count():
    raw_xml = _read_fixture("bokjiro_list.xml")

    items, total_count = BokjiroCollector._parse_page(raw_xml)

    assert total_count == 461
    assert len(items) == 5
    first = items[0]
    assert first["source"] == "bokjiro"
    assert first["service_id"] == "WLF00000024"
    assert first["title"] == "아이돌봄서비스"
    assert first["department"] == "성평등가족부"
    assert first["first_registered"] == "20210903"


def test_parse_page_raises_on_error_result_code():
    error_xml = (
        '<?xml version="1.0" encoding="UTF-8"?><wantedList>'
        "<resultCode>99</resultCode><resultMessage>INVALID_REQUEST_PARAMETER_ERROR</resultMessage>"
        "</wantedList>"
    )

    try:
        BokjiroCollector._parse_page(error_xml)
        raise AssertionError("RuntimeError를 기대했다")
    except RuntimeError as e:
        assert "INVALID_REQUEST_PARAMETER_ERROR" in str(e)


def test_parse_detail_extracts_all_fields():
    raw_xml = _read_fixture("bokjiro_detail.xml")

    detail = BokjiroCollector._parse_detail(raw_xml)

    assert detail["support_cycle"] == "1회성"
    assert detail["provision_method"] == "현금지급"
    assert detail["life_cycle"] == "임신 · 출산"
    assert detail["target_characteristic"] is None
    assert detail["interest_theme"] == "신체건강, 임신·출산"
    assert detail["contact"] == "129"
    assert len(detail["apply_methods"]) == 6
    assert detail["forms"] == [
        {
            "name": "2026년 모자보건사업 안내.pdf",
            "url": "https://bokjiro.go.kr/ssis-tbu/CmmFileUtil/getDownload.do?atcflId=20260416UUWBM1417530186675526&atcflSn=1",
        }
    ]


def test_parse_detail_raises_on_error_result_code():
    error_xml = (
        '<?xml version="1.0" encoding="UTF-8"?><wantedDetail>'
        "<resultCode>99</resultCode></wantedDetail>"
    )

    with pytest.raises(ItemDetailError) as raised:
        BokjiroCollector._parse_detail(error_xml)
    assert raised.value.kind == FailureKind.PERMANENT


def test_parse_detail_raises_on_malformed_xml():
    with pytest.raises(ItemDetailError):
        BokjiroCollector._parse_detail("not xml at all")
