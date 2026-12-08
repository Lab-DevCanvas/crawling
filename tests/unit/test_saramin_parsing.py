"""
사람인 달력 API 파싱 회귀 테스트.

tests/fixtures/saramin_calendar.json(실제 응답 저장본)을 _parse_calendar()에 넣어 검증한다.
네트워크 호출 없음(_fetch_calendar_raw는 다루지 않음 — docs/testing.md unit 원칙).
"""

import json
import os

from src.collectors.job.saramin import parser

FIXTURE_PATH = os.path.join(os.path.dirname(__file__), "..", "fixtures", "saramin_calendar.json")


def _load_fixture() -> str:
    with open(FIXTURE_PATH, encoding="utf-8") as f:
        return f.read()


def test_parse_calendar_extracts_open_jobs_for_date_key():
    raw_json = _load_fixture()
    results = parser.parse_calendar(raw_json, "20260801")

    assert len(results) > 0
    first = results[0]
    assert first["source"] == "saramin"
    assert first["source_job_id"] == "54416953"
    assert first["company"] == "(주)넥슨코리아"
    assert first["title"] == "[AI본부] AI 엔지니어 (인턴)"
    assert first["start_date"] == "2026-08-01"
    assert first["deadline"] == "2026-08-15"
    assert first["location"] == "경기 성남시 분당구"
    assert first["experience"] == "신입"
    assert first["detail_url"] == parser.build_detail_url(54416953)


def test_parse_calendar_only_includes_open_schedule_type():
    raw_json = _load_fixture()
    results = parser.parse_calendar(raw_json, "20260801")

    assert all(r["source_job_id"] for r in results)
    # rec_idx 중복 없음(달력에 CLOSE/ACCEPTANCE/APTITUDE가 섞여 있어도 OPEN만 남아야 함)
    ids = [r["source_job_id"] for r in results]
    assert len(ids) == len(set(ids))


def test_parse_calendar_excludes_job_that_also_closes_on_same_day():
    raw_json = json.dumps(
        {
            "success": True,
            "data": {
                "list": {
                    "20260903": [
                        {
                            "rec_idx": 1,
                            "schedule_type": "OPEN",
                            "opening_date": "20260903",
                            "closing_date": "20260903",
                            "company_nm": "당일 마감 회사",
                            "title": "당일 시작·마감 공고",
                        },
                        {
                            "rec_idx": 1,
                            "schedule_type": "CLOSE",
                            "opening_date": "20260903",
                            "closing_date": "20260903",
                            "company_nm": "당일 마감 회사",
                            "title": "당일 시작·마감 공고",
                        },
                        {
                            "rec_idx": 2,
                            "schedule_type": "OPEN",
                            "opening_date": "20260903",
                            "closing_date": "20260910",
                            "company_nm": "정상 회사",
                            "title": "정상 시작 공고",
                        },
                    ]
                }
            },
        }
    )

    results = parser.parse_calendar(raw_json, "20260903")

    assert [result["source_job_id"] for result in results] == ["2"]


def test_parse_calendar_returns_empty_for_unknown_date_key():
    raw_json = _load_fixture()
    assert parser.parse_calendar(raw_json, "19990101") == []


def test_parse_calendar_raises_on_invalid_json():
    import pytest

    with pytest.raises(RuntimeError):
        parser.parse_calendar("not json", "20260801")


DETAIL_FIXTURE_PATH = os.path.join(
    os.path.dirname(__file__), "..", "fixtures", "saramin_detail.html"
)


def _load_detail_fixture() -> str:
    with open(DETAIL_FIXTURE_PATH, encoding="utf-8") as f:
        return f.read()


def test_the_company_address_comes_off_the_real_detail_page():
    """실제 저장본으로 본다 — 사람인은 메타 설명 한 줄에 `홈페이지:<주소>`를 적는다."""
    assert parser.parse_homepage_url(_load_detail_fixture()) == "https://www.kakaogames.com"


def test_a_posting_without_an_address_gives_nothing():
    """없는 것을 사람인 주소로 메우면 그 필드는 '원문'을 뜻하지 못한다."""
    html = '<meta name="description" content="(주)무홈페이지, 경력:신입, 마감일:2026-12-18" >'

    assert parser.parse_homepage_url(html) is None


def test_a_page_without_the_meta_line_gives_nothing():
    """구조가 바뀌면 조용히 틀린 값을 만들지 말고 비운다 — 빈 값은 백필이 다시 집어 간다."""
    assert parser.parse_homepage_url("<html><head></head></html>") is None


def test_a_path_under_the_company_domain_is_kept():
    """공고와 더 가까운 주소를 사이트가 줄 때가 있다 — 도메인만 남기지 않는다."""
    html = '<meta name="description" content="회사, 홈페이지:jpg.josunhotel.com/main.do" >'

    assert parser.parse_homepage_url(html) == "https://jpg.josunhotel.com/main.do"


def test_the_aggregator_itself_is_not_an_origin_address():
    """사람인이 자기 주소를 적는 경우가 있다. 그것을 원문으로 저장하면 뜻이 뒤집힌다."""
    html = '<meta name="description" content="회사, 홈페이지:www.saramin.co.kr/recruit" >'

    assert parser.parse_homepage_url(html) is None


def test_text_that_is_not_an_address_is_refused():
    html = '<meta name="description" content="회사, 홈페이지:추후 공지, 마감일:2026-12-18" >'

    assert parser.parse_homepage_url(html) is None
