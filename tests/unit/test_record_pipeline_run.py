"""
수집 요약이 작업 이력에 남는 방식을 고정한다.

**왜 중요한가**: 운영 대시보드가 내보내는 "마지막 수집 상태"는 이 이력을 읽는다. 지금 그 값은
사람이 수동으로 부른 것만 반영하고 예정 실행은 한 번도 나타나지 않았다 — 관측이 비어 있던 자리가
그곳이다. 여기가 틀리면 **대시보드가 초록으로 보이는 동안 어떤 소스는 며칠째 비어 있을 수 있다.**
"""

from __future__ import annotations

import json

import pytest

from scripts.record_pipeline_run import ALL_SOURCES, main, record


@pytest.fixture
def recorded(monkeypatch, fake_db):
    """기록 대상을 메모리 저장소로 바꾼다."""
    import scripts.record_pipeline_run as module

    monkeypatch.setattr(module, "get_db", lambda: fake_db)
    return fake_db["crawl_jobs"]


def _summary(**overrides):
    base = {
        "sources": [{"source": "alpha", "exit_code": 0, "ok": True, "out_of_memory": False}],
        "total": 1,
        "succeeded": 1,
        "failed_sources": [],
        "out_of_memory_sources": [],
    }
    return {**base, **overrides}


def test_a_successful_run_is_recorded_as_completed(recorded):
    record(_summary())

    doc = recorded.find_one({})
    assert doc["status"] == "completed"
    assert doc["result"]["succeeded"] == 1


def test_the_record_is_filed_under_the_whole_collection(recorded):
    """대시보드가 이미 이 이름을 전체 수집으로 읽는다 — 다른 이름을 쓰면 예정 실행만 보이지 않는다."""
    record(_summary())

    assert recorded.find_one({})["source"] == ALL_SOURCES


def test_a_run_with_a_failed_source_is_recorded_as_failed(recorded):
    """성공으로 남기면 대시보드가 초록인 동안 어떤 소스는 비어 있을 수 있다."""
    record(_summary(failed_sources=["beta"], succeeded=0, total=1))

    doc = recorded.find_one({})
    assert doc["status"] == "failed"
    assert "beta" in doc["error"]


def test_the_failure_message_names_every_failed_source(recorded):
    """이름이 빠지면 다시 돌릴 대상을 사람이 찾아야 한다."""
    record(_summary(failed_sources=["beta", "gamma"]))

    error = recorded.find_one({})["error"]
    assert "beta" in error and "gamma" in error


def test_the_run_passes_through_running_before_finishing(recorded):
    """시작 시각이 남지 않으면 얼마나 걸렸는지 뒤에 알 수 없다."""
    record(_summary())

    doc = recorded.find_one({})
    assert doc["started_at"] is not None
    assert doc["finished_at"] is not None


# ---------------------------------------------------------------------------
# 명령줄 계약
# ---------------------------------------------------------------------------
def test_the_command_requires_exactly_one_argument(capsys):
    assert main([]) == 2
    assert main(["{}", "덤"]) == 2


def test_malformed_json_is_refused(capsys):
    assert main(["{이건 JSON이 아니다"]) == 2
    assert "읽을 수 없다" in capsys.readouterr().err


def test_a_non_object_summary_is_refused(capsys):
    assert main(["[1, 2]"]) == 2
    assert "객체여야" in capsys.readouterr().err


def test_a_valid_summary_is_recorded_through_the_command(recorded):
    assert main([json.dumps(_summary(), ensure_ascii=False)]) == 0
    assert recorded.find_one({})["status"] == "completed"


def test_a_storage_failure_does_not_crash_the_command(monkeypatch, capsys):
    """수집은 이미 끝났다. 기록 실패 때문에 수집 결과를 버리면 실패를 두 번 만든다 — 다만
    **조용히 성공으로 보고하지도 않는다.**"""
    import scripts.record_pipeline_run as module

    def boom():
        raise RuntimeError("저장소에 닿지 못했다")

    monkeypatch.setattr(module, "get_db", boom)

    assert main([json.dumps(_summary())]) == 1
    assert "기록하지 못했다" in capsys.readouterr().err
