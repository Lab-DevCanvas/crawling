"""
사람인 달력 API 파싱 회귀 테스트.

tests/fixtures/saramin_calendar.json(실제 응답 저장본)을 _parse_calendar()에 넣어 검증한다.
네트워크 호출 없음(_fetch_calendar_raw는 다루지 않음 — docs/testing.md unit 원칙).
"""

import os

from src.collectors.job import saramin

FIXTURE_PATH = os.path.join(os.path.dirname(__file__), "..", "fixtures", "saramin_calendar.json")


def _load_fixture() -> str:
    with open(FIXTURE_PATH, encoding="utf-8") as f:
        return f.read()


def test_parse_calendar_extracts_open_jobs_for_date_key():
    raw_json = _load_fixture()
    results = saramin._parse_calendar(raw_json, "20260801")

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
    assert first["detail_url"] == saramin._build_detail_url(54416953)


def test_parse_calendar_only_includes_open_schedule_type():
    raw_json = _load_fixture()
    results = saramin._parse_calendar(raw_json, "20260801")

    assert all(r["source_job_id"] for r in results)
    # rec_idx 중복 없음(달력에 CLOSE/ACCEPTANCE/APTITUDE가 섞여 있어도 OPEN만 남아야 함)
    ids = [r["source_job_id"] for r in results]
    assert len(ids) == len(set(ids))


def test_parse_calendar_returns_empty_for_unknown_date_key():
    raw_json = _load_fixture()
    assert saramin._parse_calendar(raw_json, "19990101") == []


def test_parse_calendar_raises_on_invalid_json():
    import pytest

    with pytest.raises(RuntimeError):
        saramin._parse_calendar("not json", "20260801")
