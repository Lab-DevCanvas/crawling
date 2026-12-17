"""
수집 결과가 작업 이력에 남는 방식을 고정한다.

**왜 중요한가**: 운영 대시보드가 내보내는 소스별 "마지막 수집 상태"가 이 이력을 읽는다. 그 조회는
`{"source": {"$in": [<소스명>, "all"]}}`이므로 **"전체"로 남긴 한 건이 모든 소스의 칸을 덮는다.**
그래서 소스마다 남긴다 — 그러지 않으면 열셋 중 하나만 실패해도 성공한 열둘이 전부 실패로 보이고,
예정 실행이 쌓일수록 사람이 소스 하나만 돌린 이력이 영구히 가려진다.

그리고 **비어 있는 요약을 성공으로 넘기지 않는다.** 한 건도 돌지 않은 회차를 완료로 남기면,
화면이 초록인 동안 어떤 소스는 며칠째 비어 있을 수 있다.
"""

from __future__ import annotations

import json
import shlex

import pytest

from scripts.record_pipeline_run import MalformedSummary, main, record


@pytest.fixture
def recorded(monkeypatch, fake_db):
    """기록 대상을 메모리 저장소로 바꾼다."""
    import scripts.record_pipeline_run as module

    monkeypatch.setattr(module, "get_batch_db", lambda: fake_db)
    return fake_db["crawl_jobs"]


def _row(source: str, exit_code: int = 0, *, oom: bool = False) -> dict:
    return {
        "source": source,
        "exit_code": exit_code,
        "ok": exit_code == 0,
        "out_of_memory": oom,
    }


def _summary(*rows: dict) -> dict:
    failed = [r["source"] for r in rows if r["exit_code"] != 0]
    return {
        "sources": list(rows),
        "total": len(rows),
        "succeeded": len(rows) - len(failed),
        "failed_sources": failed,
        "out_of_memory_sources": [r["source"] for r in rows if r.get("out_of_memory")],
    }


# ---------------------------------------------------------------------------
# 소스마다 한 건 — 대시보드 분해능
# ---------------------------------------------------------------------------
def test_each_source_gets_its_own_record(recorded):
    """**이 파일의 핵심이다.** 한 건으로 묶으면 그 한 건이 모든 소스의 칸을 덮는다."""
    record(_summary(_row("alpha"), _row("beta"), _row("gamma")))

    assert sorted(doc["source"] for doc in recorded.find({})) == ["alpha", "beta", "gamma"]


def test_nothing_is_filed_under_all(recorded):
    """`"all"`로 남기면 소스별 조회가 그것을 집어가 소스마다의 상태가 사라진다."""
    record(_summary(_row("alpha"), _row("beta")))

    assert recorded.count_documents({"source": "all"}) == 0


def test_a_failing_source_does_not_mark_the_others_failed(recorded):
    """하나가 실패해도 성공한 소스는 성공으로 남아야 한다."""
    record(_summary(_row("alpha"), _row("beta", 1)))

    states = {doc["source"]: doc["status"] for doc in recorded.find({})}
    assert states == {"alpha": "completed", "beta": "failed"}


def test_a_successful_source_keeps_its_result(recorded):
    record(_summary(_row("alpha")))

    doc = recorded.find_one({"source": "alpha"})
    assert doc["status"] == "completed"
    assert doc["result"]["exit_code"] == 0


def test_a_memory_kill_is_named_in_the_failure(recorded):
    """상한 초과와 그 밖의 실패는 손 쓸 곳이 다르다 — 구별이 기록에서 사라지면 "메모리를 더 줘야
    한다"가 어디에도 나타나지 않는다."""
    record(_summary(_row("beta", 137, oom=True)))

    error = recorded.find_one({"source": "beta"})["error"]
    assert "메모리 상한 초과" in error
    assert "137" in error


def test_a_plain_failure_is_not_called_a_memory_kill(recorded):
    record(_summary(_row("beta", 1)))

    assert "메모리" not in recorded.find_one({"source": "beta"})["error"]


def test_each_record_passes_through_running(recorded):
    """시작 시각이 없으면 얼마나 걸렸는지 뒤에 알 수 없다."""
    record(_summary(_row("alpha")))

    doc = recorded.find_one({"source": "alpha"})
    assert doc["started_at"] is not None and doc["finished_at"] is not None


# ---------------------------------------------------------------------------
# 비어 있거나 어긋난 요약은 거절한다
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "summary",
    [
        {},
        {"total": 0, "sources": []},
        {"sources": "alpha"},
        {"sources": [{"source": "alpha"}]},
        {"sources": [{"source": "alpha", "exit_code": "0"}]},
        {"sources": ["alpha"]},
    ],
)
def test_a_summary_without_usable_sources_is_refused(recorded, summary):
    """한 건도 돌지 않은 회차는 성공한 회차가 아니다 — 완료로 남기면 화면이 초록인 동안 어떤
    소스는 며칠째 비어 있을 수 있다."""
    with pytest.raises(MalformedSummary):
        record(summary)

    assert recorded.count_documents({}) == 0


# ---------------------------------------------------------------------------
# 명령줄 계약
# ---------------------------------------------------------------------------
def test_the_command_requires_exactly_one_argument():
    assert main([]) == 2
    assert main(["{}", "덤"]) == 2


def test_malformed_json_is_refused(capsys):
    assert main(["{이건 JSON이 아니다"]) == 2
    assert "읽을 수 없다" in capsys.readouterr().err


def test_a_non_object_summary_is_refused(capsys):
    assert main(["[1, 2]"]) == 2
    assert "객체여야" in capsys.readouterr().err


def test_an_empty_summary_exits_with_a_usage_error(recorded, capsys):
    """저장소 장애(1)와 **요약이 잘못된 것**(2)을 구별한다 — 손 쓸 곳이 다르다."""
    assert main(["{}"]) == 2
    assert "소스별 결과가 없다" in capsys.readouterr().err


def test_a_valid_summary_is_recorded_through_the_command(recorded):
    assert main([json.dumps(_summary(_row("alpha")), ensure_ascii=False)]) == 0
    assert recorded.find_one({"source": "alpha"})["status"] == "completed"


def test_a_storage_failure_does_not_crash_the_command(monkeypatch, capsys):
    """수집은 이미 끝났다. 기록 실패로 수집 결과를 버리면 실패를 두 번 만든다 — 다만 **조용히
    성공으로 보고하지도 않는다.**"""
    import scripts.record_pipeline_run as module

    def boom():
        raise RuntimeError("저장소에 닿지 못했다")

    monkeypatch.setattr(module, "get_batch_db", boom)

    assert main([json.dumps(_summary(_row("alpha")))]) == 1
    assert "기록하지 못했다" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# 실패한 소스의 출력이 들어 있는 요약도 기계를 건너온다
# ---------------------------------------------------------------------------
def test_a_failed_round_survives_the_trip_to_the_other_machine(recorded):
    """출력에는 주소의 `&`, 줄바꿈, 셸 문법이 그대로 들어 있다. 그 글자 때문에 명령이 거절되면
    **실패한 회차일수록** 기록이 남지 않는다."""
    from scripts.orchestration.containers import (
        CommandResult,
        ContainerSpec,
        SourceOutcome,
        record_summary,
        summarize,
    )
    from scripts.orchestration.remote import RemoteHost

    output = "GET https://x.example/?a=1&b=2 | $(whoami) `id`; 실패\n" * 2000
    summary = summarize(
        [SourceOutcome(source=f"source{n}", exit_code=137, output=output) for n in range(14)]
    )
    sent: list[list[str]] = []
    record_summary(
        ContainerSpec(
            image="image",
            memory_limit="400m",
            env_file="/etc/taco.env",
            host=RemoteHost(project="p", zone="z", name="vm"),
        ),
        summary,
        runner=lambda command: (sent.append(list(command)), CommandResult(0, ""))[1],
    )

    remote = sent[0][-1].removeprefix("--command=")
    assert len(remote) < 100_000
    arguments = shlex.split(remote)
    assert main(arguments[arguments.index("--encoded") :]) == 0
    assert recorded.count_documents({}) == 14


def test_a_broken_encoded_summary_is_reported_not_raised(recorded):
    assert main(["--encoded", "이것은 부호화한 값이 아니다"]) != 0
    assert main(["--encoded", "AAAA"]) != 0
