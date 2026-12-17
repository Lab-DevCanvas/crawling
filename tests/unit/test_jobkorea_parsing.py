"""
잡코리아 일간 일정/상세페이지/직무 코드 테이블 파싱 회귀 테스트.

tests/fixtures/jobkorea_detail.html, jobkorea_classification.json(실제 응답 저장본)과 일간 일정
HTML 조각을 각 parse_*()에 넣어 검증한다. 네트워크 호출 없음(fetch_*_raw는 다루지 않음 —
docs/testing.md unit 원칙).
"""

import os
import tracemalloc

from src.collectors.job.jobkorea import client, parser, rsc

FIXTURES_DIR = os.path.join(os.path.dirname(__file__), "..", "fixtures")


def _load_fixture(name: str) -> str:
    with open(os.path.join(FIXTURES_DIR, name), encoding="utf-8") as f:
        return f.read()


# ── 일간 일정 ─────────────────────────────────────────────────────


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


def test_homepage_url_from_real_response():
    html = _load_fixture("jobkorea_homepage.html")
    assert parser.extract_application_url(html, "50498095") == "https://dbgroup.recruiter.co.kr"
    assert parser.parse_detail(html, {})["application_url"] == "https://dbgroup.recruiter.co.kr"


def _application_html(data, key="JOBS", native_id="123"):
    import json

    stream = json.dumps({"queries": [{"queryKey": [key, native_id], "state": {"data": data}}]})
    # 실제 전송처럼 JSON의 중간에서 청크가 끊겨도 복구된다.
    return "".join(
        "<script>self.__next_f.push([1," + json.dumps(part) + "])</script>"
        for part in (stream[:17], stream[17:])
    )


def test_legacy_homepage_and_online_application():
    for options, expected in [
        (
            [{"type": "HOMEPAGE", "contents": ["https://example.com/apply?a=1&b=2"]}],
            "https://example.com/apply?a=1&b=2",
        ),
        ([{"type": "ONLINE", "contents": None}], None),
    ]:
        html = _application_html({"base": {"reception": {"receptionOptions": options}}})
        assert parser.extract_application_url(html, "123") == expected


def test_application_missing_or_invalid_is_failure_not_absence():
    import pytest

    for html in [
        "",
        _application_html({}, key="AI_RECOMMEND_LIST"),
        _application_html({}, native_id="456"),
        _application_html({"base": {"reception": {"receptionOptions": []}}}),
        _application_html({"reception": {"applicationTypes": []}}, key="POSITION_JOB"),
        '<script>self.__next_f.push([1,"bad\\x"])</script>',
        _application_html(
            {"base": {"reception": {"receptionOptions": [{"type": "HOMEPAGE", "contents": None}]}}}
        ),
    ]:
        with pytest.raises(RuntimeError, match="지원 정보"):
            parser.extract_application_url(html, "123")


def test_homepage_url_validation():
    import pytest

    for urls in [
        [None],
        [""],
        ["javascript:alert(1)"],
        ["//example.com"],
        ["https://user:password@example.com"],
        ["https://example.com/a b"],
        ["https://one.example", "https://two.example"],
    ]:
        html = _application_html(
            {"base": {"reception": {"receptionOptions": [{"type": "HOMEPAGE", "contents": urls}]}}}
        )
        with pytest.raises(RuntimeError):
            parser.extract_application_url(html, "123")


def test_position_online_ignores_recommended_homepage():
    html = _application_html({"reception": {"applicationTypes": ["ONLINE"]}}, "POSITION_JOB")
    html += _application_html(
        {"homepageApplicationOption": {"url": "https://wrong.example"}}, "AI_RECOMMEND_LIST"
    )
    assert parser.extract_application_url(html, "123") is None


def test_job_id_is_case_insensitive():
    assert (
        parser.extract_job_id("https://www.jobkorea.co.kr/recruit/gi_read/50498095") == "50498095"
    )


def test_position_layout_without_server_rendered_conditions():
    result = parser.parse_detail(_load_fixture("jobkorea_positions.html"), {}, "50513204")
    assert result["deadline"] == "2026-12-23"
    assert result["start_date"] == "2026-12-10"
    assert result["location"] == "서울 용산구"
    assert result["experience"] == "신입·경력"
    assert result["employment_type"] == "정규직"
    assert len(result["positions"]) == result["position_count"] == 9
    assert result["positions"][0]["experience"] == "경력 15년 이상"
    assert result.get("detail_text") is None  # 이미지 본문을 텍스트로 추정하지 않는다.


def test_queries_are_scoped_to_requested_job():
    import pytest

    from src.collectors.job.jobkorea.rsc import job_queries

    html = _application_html({"title": "target"}) + _application_html(
        {"title": "other"}, native_id="456"
    )
    assert job_queries(html, "123")["JOBS"]["title"] == "target"
    with pytest.raises(ValueError, match="모호"):
        job_queries(html)


def test_structured_summary_does_not_erase_legacy_career_range():
    html = _load_fixture("jobkorea_positions.html")
    html += '<div data-sentry-component="QualificationItem"><span>경력</span><div>경력 3년 이상</div></div>'
    assert parser.parse_detail(html, {}, "50513204")["experience"] == "경력 3년 이상"


# ── 큰 상세페이지 ─────────────────────────────────────────────────


def test_a_multi_megabyte_chunk_is_read_without_building_a_backtrack_stack():
    """본문에 그림을 글로 넣은 공고는 조각 하나가 4MB를 넘는다. 되돌아갈 자리를 글자마다 쌓으면
    그 조각 하나가 수집 컨테이너의 메모리 상한을 다 쓴다."""
    body = 'a\\"b' * 1_000_000
    html = f'<script>self.__next_f.push([1,"{body}"])</script>'

    tracemalloc.start()
    [match] = rsc.RSC_CHUNK.finditer(html)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert match.end(1) - match.start(1) == len(body)
    assert peak < 40_000_000


def test_a_chunk_without_an_end_is_not_matched():
    assert rsc.RSC_CHUNK.search('self.__next_f.push([1,"끝나지 않는 글') is None
