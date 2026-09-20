"""
src/collectors/base.py(BaseCollector)의 재시도/저장 계약 최소 테스트.

역할/범위: 실제 사이트 호출 없이, fetch_today가 실패했다 성공하는 시나리오에서 재시도 횟수와 저장 결과가
계약대로 동작하는지만 검증한다(fetch/parse 로직 자체는 각 사이트 collector의 몫이라 여기서 다루지 않음).
"""

import json
from datetime import datetime

from src.collectors.base import BaseCollector
from src.collectors.constants import KST


def _saved_date():
    """save()가 파일명에 쓰는 날짜. run()이 KST로 계산하므로(src/collectors/base.py) 테스트도
    같은 기준을 써야 한다 — 실행 환경의 로컬 시간대(CI는 UTC)로 계산하면 KST와 날짜가 갈리는
    시간대(UTC 15:00~24:00)에만 실패하는 테스트가 된다."""
    return datetime.now(KST).date()


class _FlakyCollector(BaseCollector):
    source = "flaky_test_source"
    retry_delay = 0  # 테스트에서는 대기하지 않음

    def __init__(self):
        self.attempts = 0

    def fetch_today(self) -> list[dict]:
        self.attempts += 1
        if self.attempts < 2:
            raise RuntimeError("transient failure")
        return [{"id": 1}]

    def fetch_all(self) -> list[dict]:
        return self.fetch_today()


def test_run_retries_then_succeeds(tmp_path, monkeypatch):
    collector = _FlakyCollector()
    monkeypatch.setattr(collector, "_module_dir", lambda: str(tmp_path))

    items = collector.run(mode="today")

    assert items == [{"id": 1}]
    assert collector.attempts == 2

    # 기본값(COLLECTOR_SAVE_LOCAL_JSON 미설정)으로는 로컬 JSON을 남기지 않는다 — MongoDB 저장과
    # 별개로 컨테이너 디스크에 원본을 중복 적재하지 않기 위한 설계(src/collectors/base.py 참고).
    saved_file = tmp_path / "res" / f"results_{_saved_date()}.json"
    assert not saved_file.exists()


def test_run_saves_local_json_when_opted_in(tmp_path, monkeypatch):
    """COLLECTOR_SAVE_LOCAL_JSON=1일 때만 로컬 디버깅용 JSON을 남긴다."""
    monkeypatch.setenv("COLLECTOR_SAVE_LOCAL_JSON", "1")
    collector = _FlakyCollector()
    monkeypatch.setattr(collector, "_module_dir", lambda: str(tmp_path))

    items = collector.run(mode="today")

    assert items == [{"id": 1}]
    saved_file = tmp_path / "res" / f"results_{_saved_date()}.json"
    assert saved_file.exists()
    saved = json.loads(saved_file.read_text(encoding="utf-8"))
    assert saved["count"] == 1


def test_run_raises_after_exhausting_retries(tmp_path, monkeypatch):
    class _AlwaysFails(BaseCollector):
        source = "always_fails"
        retry_count = 1
        retry_delay = 0

        def fetch_today(self):
            raise RuntimeError("boom")

        def fetch_all(self):
            return self.fetch_today()

    collector = _AlwaysFails()
    monkeypatch.setattr(collector, "_module_dir", lambda: str(tmp_path))

    try:
        collector.run(mode="today")
        raise AssertionError("예외가 발생해야 한다")
    except RuntimeError as e:
        assert str(e) == "boom"
