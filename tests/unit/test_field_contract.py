"""수집 데이터 품질 기준이 모든 소스에 있고, 미달이 회차 판정과 자동 수정 입력까지 전달되는지 검증한다."""

import json

import pytest

from dags._config import REPO_ROOT
from scripts.orchestration import repair_events
from scripts.orchestration.containers import (
    CommandResult,
    ContainerSpec,
    collect_source,
    failure_reason,
    quality_reason,
    summarize_records,
)
from scripts.repair_round import refuse_before_the_model, signal_from_event
from scripts.run_collectors import RESULT_PREFIX
from src.core.services.collection.field_contract import MIN_FILL, contract_violations
from src.core.services.collection.schema_mapping import SOURCE_NORMALIZERS
from src.core.services.repair.classify import Verdict, classify


def _documents(count: int, **changes) -> list[dict]:
    document = {
        "title": "t",
        "detail_url": "https://example.test",
        "organization": {"name": "기관"},
        "period_status": "ongoing",
        "regions": ["SEOUL"],
        "tags": ["민영"],
    }
    return [{**document, **changes} for _ in range(count)]


def test_every_registered_source_declares_a_contract():
    assert set(MIN_FILL) == set(SOURCE_NORMALIZERS)


def test_an_emptied_field_is_reported():
    assert contract_violations("applyhome", _documents(30)) == []
    assert contract_violations("applyhome", _documents(30, organization=None)) == [
        "organization 채움 비율 0% (최소 90%, 30건)"
    ]


def test_unknown_period_counts_as_empty():
    found = contract_violations("applyhome", _documents(30, period_status="unknown"))
    assert found and found[0].startswith("period ")


def test_small_rounds_are_not_judged():
    assert contract_violations("applyhome", _documents(5, organization=None)) == []


def test_quality_issue_reaches_the_round_judgement_and_the_repair_event():
    line = RESULT_PREFIX + json.dumps(
        {"source": "applyhome", "raw": 30, "common": 30, "quality_issues": ["region 0%"]}
    )
    outcome = collect_source(
        ContainerSpec(image="collector", memory_limit="400m", env_file="/etc/taco/collector.env"),
        "applyhome",
        runner=lambda command: CommandResult(exit_code=0, stdout=line),
    )
    summary = summarize_records([json.loads(json.dumps(outcome.as_record()))])

    # 수집 자체는 성공이다. 품질은 별도 사유로 알린다.
    assert failure_reason(summary) is None
    assert quality_reason(summary) == "applyhome: region 0%"
    event = repair_events.quality_event(summary)
    assert event is not None
    assert event["code"] == "COLLECTION_QUALITY"
    assert event["frames"][0]["file"] == "src/collectors/housing/applyhome/applyhome.py"


@pytest.mark.parametrize("source", sorted(SOURCE_NORMALIZERS))
def test_the_loop_treats_a_quality_issue_of_every_source_as_code(source):
    """고리가 거절하면 품질 미달은 알림으로만 남는다. 수집기 파일이 없는 이벤트는 거절된다."""
    event = repair_events.quality_event({"quality_issues": {source: ["region 0%"]}})
    assert event is not None
    signal = signal_from_event(event)

    assert classify(signal.for_classify()) is Verdict.CODE
    assert refuse_before_the_model(signal) is None
    for frame in event["frames"]:
        assert (REPO_ROOT / frame["file"]).is_file()
        assert "src/collectors/" in frame["file"]


def test_a_clean_round_raises_nothing():
    summary = summarize_records([{"source": "applyhome", "exit_code": 0, "collected": 30}])
    assert quality_reason(summary) == ""
    assert repair_events.quality_event(summary) is None
