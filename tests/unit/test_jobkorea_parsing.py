"""
잡코리아 달력/상세페이지/직무 코드 테이블 파싱 회귀 테스트.

tests/fixtures/jobkorea_calendar.html, jobkorea_detail.html, jobkorea_classification.json
(모두 실제 응답 저장본)을 각 _parse_*()에 넣어 검증한다. 네트워크 호출 없음(_fetch_*_raw는
다루지 않음 — docs/testing.md unit 원칙).
"""

import os

from src.collectors.job.jobkorea import client, parser

FIXTURES_DIR = os.path.join(os.path.dirname(__file__), "..", "fixtures")


def _load_fixture(name: str) -> str:
    with open(os.path.join(FIXTURES_DIR, name), encoding="utf-8") as f:
        return f.read()


# ── 달력 ──────────────────────────────────────────────────────────


def test_parse_calendar_extracts_start_entries_for_target_day():
    html = _load_fixture("jobkorea_calendar.html")
    entries = parser.parse_calendar(html, "26")

    assert len(entries) > 0
    assert all(e["detail_url"] for e in entries)
    assert any(e["company"] == "삼지전자㈜" for e in entries)
    first = entries[0]
    assert first["job_id"] == parser.extract_job_id(first["detail_url"])


def test_parse_calendar_raises_when_target_day_not_found():
    import pytest

    html = _load_fixture("jobkorea_calendar.html")
    with pytest.raises(RuntimeError):
        parser.parse_calendar(html, "99")


def test_parse_calendar_raises_on_missing_calform():
    import pytest

    with pytest.raises(RuntimeError):
        parser.parse_calendar("<html><body>no table here</body></html>", "26")


def test_parse_day_extracts_all_start_entries_and_excludes_deadlines():
    html = """
    <ul class="filterList AgiList" data-date="20260903">
      <li class="AgiCntnts">
        <div class="co"><div class="coTit"><span>시작</span>
          <a href="/Recruit/GI_Read/101?Oem_Code=C1">첫 회사</a>
        </div></div>
      </li>
      <li class="AgiCntnts">
        <div class="co"><div class="coTit"><span>시작</span>
          <a href="/Recruit/GI_Read/102?Oem_Code=C1">숨겨졌던 회사</a>
        </div></div>
      </li>
      <li class="AgiCntnts">
        <div class="co"><div class="coTit"><span>마감</span>
          <a href="/Recruit/GI_Read/103?Oem_Code=C1">마감 회사</a>
        </div></div>
      </li>
    </ul>
    """

    entries = parser.parse_day(html, client.CALENDAR_DAY_URL)

    assert [entry["job_id"] for entry in entries] == ["101", "102"]
    assert [entry["company"] for entry in entries] == ["첫 회사", "숨겨졌던 회사"]
    assert all(entry["detail_url"].startswith("https://www.jobkorea.co.kr/") for entry in entries)


def test_parse_day_raises_on_missing_schedule_list():
    import pytest

    with pytest.raises(RuntimeError):
        parser.parse_day("<html><body>no schedule here</body></html>", client.CALENDAR_DAY_URL)


# ── 직무 코드 테이블 ──────────────────────────────────────────────


def test_parse_classification_table_maps_code_to_name():
    raw_json = _load_fixture("jobkorea_classification.json")
    table = parser.parse_classification_table(raw_json)

    assert len(table) > 0
    assert all(isinstance(v, str) for v in table.values())


# ── 상세페이지 ────────────────────────────────────────────────────


def test_parse_detail_extracts_all_fields():
    html = _load_fixture("jobkorea_detail.html")
    classification = parser.parse_classification_table(
        _load_fixture("jobkorea_classification.json")
    )

    result = parser.parse_detail(html, classification)

    assert result["company"] == "삼지전자㈜"
    assert result["title"] == "[각 부문별 채용] 시스템개발팀, 구매자재팀, 기술영업"
    assert result["start_date"] == "2026-08-26"
    assert result["deadline"] == "2026-10-25"
    assert result["location"] == "경기 화성시"
    assert "신입" in result["experience"]
    assert "정규직" in result["employment_type"]
    assert "소프트웨어개발자" in result["job_category"]


def test_parse_detail_job_category_empty_when_classification_table_empty():
    html = _load_fixture("jobkorea_detail.html")
    result = parser.parse_detail(html, {})
    assert result["job_category"] == []


def test_parse_detail_returns_defaults_on_empty_html():
    result = parser.parse_detail("<html></html>", {})
    assert result == parser.empty_detail()
