"""
job/(사람인·잡코리아) collector 최소 테스트.

역할/범위: 실제 사이트에 네트워크 요청을 하지 않는 두 종류만 검증한다.
1. 순수 파싱 헬퍼(날짜/지역/meta_tag 파싱) — 사이트 응답 형식이 그대로라면 항상 성립해야 하는 로직.
2. SaraminCollector/JobkoreaCollector가 BaseCollector 계약(source, fetch_today/fetch_all, run())을
   올바르게 만족하는지 — crawl_saramin/crawl_jobkorea 자체(HTTP 호출)는 monkeypatch로 대체한다.

crawl_saramin()/crawl_jobkorea() 내부의 실제 HTTP 파싱 로직은 여기서 다루지 않는다(그건 각 모듈을
`python -m src.collectors.job.<site>`로 직접 실행해 수동 검증하는 기존 방식을 유지 — docs/testing.md 원칙).
"""

from datetime import datetime

from src.collectors.constants import KST
from src.collectors.job.jobkorea import JobkoreaCollector
from src.collectors.job.jobkorea import collector as jobkorea_collector
from src.collectors.job.jobkorea import parser as jobkorea_parser
from src.collectors.job.saramin import SaraminCollector
from src.collectors.job.saramin import collector as saramin_collector
from src.collectors.job.saramin import parser as saramin_parser

# ── 사람인 파싱 헬퍼 ──────────────────────────────────────────────


def test_saramin_fmt_date_converts_yyyymmdd():
    assert saramin_parser.fmt_date("20260913") == "2026-09-13"


def test_saramin_fmt_date_passthrough_on_bad_input():
    assert saramin_parser.fmt_date("") is None
    assert saramin_parser.fmt_date(None) is None


def test_saramin_parse_meta_tag_splits_location_and_experience():
    location, experience = saramin_parser.parse_meta_tag("서울 종로구 · 신입")
    assert location == "서울 종로구"
    assert experience == "신입"


def test_saramin_parse_meta_tag_handles_empty():
    assert saramin_parser.parse_meta_tag("") == (None, None)


def test_saramin_build_detail_url():
    url = saramin_parser.build_detail_url(54737710)
    assert "rec_idx=54737710" in url


# ── 잡코리아 파싱 헬퍼 ─────────────────────────────────────────────


def test_jobkorea_parse_date():
    assert jobkorea_parser.parse_date("2026.08.13(목)") == "2026-08-13"


def test_jobkorea_parse_date_handles_none():
    assert jobkorea_parser.parse_date("") is None


def test_jobkorea_extract_job_id():
    assert jobkorea_parser.extract_job_id("/Recruit/GI_Read/12345?Oem_Code=1") == "12345"
    assert jobkorea_parser.extract_job_id("/no/id/here") is None


def test_jobkorea_extract_region_stops_before_road_name():
    assert (
        jobkorea_parser.extract_region("경기 과천시 과천대로7다길 52 (갈현동) 광동과천타워")
        == "경기 과천시"
    )


# ── BaseCollector 계약 (SaraminCollector / JobkoreaCollector) ────


def test_saramin_collector_source_and_fetch(monkeypatch, tmp_path):
    monkeypatch.setattr(
        saramin_collector,
        "crawl_saramin",
        lambda target_date: [{"source": "saramin", "title": "t"}],
    )
    collector = SaraminCollector()
    assert collector.source == "saramin"
    assert collector.fetch_today() == [{"source": "saramin", "title": "t"}]
    assert collector.fetch_all() == collector.fetch_today()


def test_saramin_collector_run_saves_via_base_collector(monkeypatch, tmp_path):
    """COLLECTOR_SAVE_LOCAL_JSON=1로 켰을 때 result_namespace가 저장 경로에 반영되는지 확인한다
    (기본값에서의 저장 여부 자체는 tests/unit/test_base_collector.py가 전담)."""
    monkeypatch.setenv("COLLECTOR_SAVE_LOCAL_JSON", "1")
    monkeypatch.setattr(
        saramin_collector,
        "crawl_saramin",
        lambda target_date: [{"source": "saramin", "title": "t"}],
    )
    collector = SaraminCollector()
    monkeypatch.setattr(collector, "_module_dir", lambda: str(tmp_path))
    items = collector.run(mode="today")
    assert items == [{"source": "saramin", "title": "t"}]
    # 저장 파일명의 날짜는 KST 기준이다(src/collectors/base.py의 run()). 실행 환경의 로컬
    # 시간대(CI는 UTC)로 계산하면 KST와 날짜가 갈리는 시간대에 테스트가 실패한다.
    saved_date = datetime.now(KST).date()
    assert (tmp_path / "res" / "saramin" / f"results_{saved_date}.json").exists()


def test_jobkorea_collector_source_and_fetch(monkeypatch):
    monkeypatch.setattr(
        jobkorea_collector,
        "crawl_jobkorea",
        lambda target_date, classification=None, tracker=None: [
            {"source": "jobkorea", "title": "t"}
        ],
    )
    collector = JobkoreaCollector()
    assert collector.source == "jobkorea"
    assert collector.fetch_today() == [{"source": "jobkorea", "title": "t"}]
    assert collector.fetch_all() == collector.fetch_today()


def test_job_collectors_use_separate_result_namespaces():
    assert SaraminCollector.result_namespace == "saramin"
    assert JobkoreaCollector.result_namespace == "jobkorea"
