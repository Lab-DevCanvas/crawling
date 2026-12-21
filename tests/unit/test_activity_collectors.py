"""
대외활동(공모전 제외) collector 3종의 BaseCollector 계약 최소 테스트.

역할/범위: 실제 사이트에 네트워크 요청을 하지 않는다 — 각 collector의 `_fetch()`(사이트별 실제
HTTP/파싱 로직)를 monkeypatch로 대체하고, `source` 값과 `fetch_today`/`fetch_all`/`run()`이
BaseCollector 계약대로 동작하는지만 검증한다. 실제 파싱 로직(HTML/RSC 페이로드 구조)은 각 모듈을
`python -m src.collectors.activity.<site>`로 직접 실행해 수동 검증하는 기존 방식을 유지한다
(docs/testing.md 원칙).
"""

from src.collectors.activity.allforyoung.allforyoung import AllforyoungCollector
from src.collectors.activity.campuspick.campuspick_activity import CampuspickActivityCollector
from src.collectors.activity.linkareer.linkareer_activity import LinkareerActivityCollector

_SAMPLE_ITEM = {"title": "sample", "period_status": "ongoing"}


def test_linkareer_activity_collector_contract(monkeypatch, tmp_path):
    collector = LinkareerActivityCollector()
    monkeypatch.setattr(collector, "_fetch", lambda *, everything=False: [_SAMPLE_ITEM])
    monkeypatch.setattr(collector, "_module_dir", lambda: str(tmp_path))

    assert collector.source == "linkareer_activity"
    assert collector.fetch_today() == [_SAMPLE_ITEM]
    assert collector.fetch_all() == collector.fetch_today()

    # run()의 로컬 JSON 저장 자체(기본 꺼짐, COLLECTOR_SAVE_LOCAL_JSON=1일 때만 동작)는
    # tests/unit/test_base_collector.py가 전담 검증한다 — 여기서는 items 반환 계약만 본다.
    items = collector.run(mode="today")
    assert items == [_SAMPLE_ITEM]


def test_campuspick_activity_collector_contract(monkeypatch):
    collector = CampuspickActivityCollector()
    monkeypatch.setattr(collector, "_fetch", lambda: [_SAMPLE_ITEM])

    assert collector.source == "campuspick_activity"
    assert collector.fetch_today() == [_SAMPLE_ITEM]
    assert collector.fetch_all() == collector.fetch_today()


def test_allforyoung_collector_contract(monkeypatch):
    collector = AllforyoungCollector()
    monkeypatch.setattr(collector, "_fetch", lambda: [_SAMPLE_ITEM])

    assert collector.source == "allforyoung"
    assert collector.fetch_today() == [_SAMPLE_ITEM]
    assert collector.fetch_all() == collector.fetch_today()
