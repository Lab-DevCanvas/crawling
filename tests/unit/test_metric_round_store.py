"""지표 회차를 쌓고 꺼내는 계약, 그리고 명령 조립의 계약.

이 파일이 고정하는 것 넷이다.

- **판정에 쓰인 지표와 지표판에만 오른 지표를 가려 담는다.** 가리지 않으면 사람이 임계를 보고
  그 지표가 회차를 막는다고 읽는다 — 기계가 만든 라벨에서 나온 지표는 지금 아무것도 막지 않는다.
- **처음 담긴 회차를 다시 담아도 하나다.** 같은 회차가 둘이면 화면이 같은 판정을 두 번 보인다.
- **옛 문서의 빠진 열을 안전한 쪽으로 읽는다.** `gating`이 없던 회차는 전부 판정에 쓰였다.
- **파이프라인 3단의 명령이 한도 0을 생략으로 읽는다.** "질문 0개"로 읽으면 회차가 아무것도
  하지 않고 성공한다.
"""

from __future__ import annotations

from datetime import UTC, datetime

import mongomock

from scripts.orchestration.evaluation import (
    EVIDENCE_UNREADABLE_EXIT_CODE,
    GOLDEN_STAGE,
    JUDGE_STAGE,
    SUITE_STAGES,
    build_golden_command,
    build_rag_evidence_command,
    selected_stages,
    stage_failure_reason,
    suite_failure_reason,
)
from src.api.presenters.metric_round_presenter import to_metric_round_list
from src.core.types.metric_round import MetricReading, MetricRound
from src.infra.repositories.metric_round_repository import MetricRoundRepository

NOW = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)


def _round(round_id: str = "r1", **overrides: object) -> MetricRound:
    base: dict[str, object] = {
        "id": round_id,
        "created_at": NOW,
        "pipeline": "rag",
        "variant": "baseline",
        "status": "warn",
        "readings": (
            MetricReading(name="rag.recall_at_k", value=0.8, sample_size=30),
            MetricReading(name="rag.top_fit_ratio", value=0.6, sample_size=30, gating=False),
        ),
        "warnings": ("rag.top_fit_ratio: 0.6 (표본 30) — 기계가 만든 라벨이라...",),
        "commit": "abc1234",
        "golden_set": {"questions": 50, "gating_questions": 49, "judged_items": 120},
    }
    base.update(overrides)
    return MetricRound(**base)  # type: ignore[arg-type]


def _store():
    return MetricRoundRepository(mongomock.MongoClient()["metric_round_test"])


# --- 쌓고 꺼내기 ----------------------------------------------------------------


def test_a_round_survives_a_round_trip():
    store = _store()

    store.save(_round())
    found = store.recent(10)

    assert [one.id for one in found] == ["r1"]
    assert found[0].pipeline == "rag"
    assert found[0].variant == "baseline"
    assert found[0].commit == "abc1234"
    assert found[0].golden_set["questions"] == 50


def test_saving_the_same_round_twice_keeps_one():
    """같은 회차가 둘이면 화면이 같은 판정을 두 번 보인다."""
    store = _store()

    store.save(_round())
    store.save(_round(status="fail"))

    found = store.recent(10)
    assert len(found) == 1
    assert found[0].status == "fail"


def test_rounds_come_back_newest_first():
    store = _store()

    store.save(_round("old", created_at=datetime(2026, 11, 1, tzinfo=UTC)))
    store.save(_round("new", created_at=datetime(2026, 11, 24, tzinfo=UTC)))

    assert [one.id for one in store.recent(10)] == ["new", "old"]


def test_a_pipeline_filter_narrows_the_list():
    store = _store()

    store.save(_round("rag-one", pipeline="rag"))
    store.save(_round("collection-one", pipeline="collection"))

    assert [one.id for one in store.recent(10, pipeline="rag")] == ["rag-one"]
    assert len(store.recent(10)) == 2


def test_the_panel_only_flag_survives():
    """가리지 않으면 사람이 임계를 보고 그 지표가 회차를 막는다고 읽는다."""
    store = _store()

    store.save(_round())
    found = store.recent(10)[0]

    assert [r.name for r in found.gated] == ["rag.recall_at_k"]
    assert [r.name for r in found.panel_only] == ["rag.top_fit_ratio"]


def test_an_old_document_without_the_flag_is_read_as_gating():
    """그때는 기계 라벨 지표가 없었으므로 전부 판정에 쓰였다 — 거짓으로 읽으면 옛 회차가
    전부 '판정에 쓰이지 않았다'로 보인다."""
    database = mongomock.MongoClient()["metric_round_test"]
    database["evaluation_metric_rounds"].insert_one(
        {
            "round_id": "legacy",
            "created_at": NOW,
            "pipeline": "collection",
            "readings": [{"name": "collection.duplicate_rate", "value": 0.0, "sample_size": 50}],
        }
    )

    found = MetricRoundRepository(database).recent(10)[0]

    assert found.readings[0].gating is True


# --- 화면이 받는 모양 ------------------------------------------------------------


def test_the_presenter_carries_the_gating_flag_to_the_screen():
    response = to_metric_round_list([_round()])

    flags = {r.name: r.gating for r in response.rounds[0].readings}
    assert flags == {"rag.recall_at_k": True, "rag.top_fit_ratio": False}


def test_the_presenter_trims_the_time_to_seconds():
    """밀리초는 화면에서 아무 뜻이 없다."""
    response = to_metric_round_list([_round()])

    assert response.rounds[0].created_at == "2026-11-25T09:00:00+00:00"


# --- 파이프라인 3단의 명령 ------------------------------------------------------


def test_a_zero_limit_is_omitted_not_passed():
    """'질문 0개'로 읽으면 회차가 아무것도 하지 않고 성공한다."""
    assert "--limit" not in build_golden_command(limit=0)
    assert "--limit" not in build_rag_evidence_command(limit=0)


def test_a_positive_limit_is_passed():
    assert "--limit" in build_golden_command(limit=5)
    assert "5" in build_golden_command(limit=5)


def test_a_dry_run_wins_over_questions_only():
    """둘 다 담으면 진입점의 순서에 달리게 되고, 배선을 읽는 사람이 그것을 알 수 없다."""
    command = build_golden_command(questions_only=True, dry_run=True)

    assert command[-1] == "--dry-run"
    assert "--questions-only" not in command


def test_an_empty_variant_is_not_passed():
    """빈 값을 넘기면 그 기계의 설정이 가려지고, 가려진 자리에서 코드 기본값이 쓰인다."""
    assert "--variant" not in build_rag_evidence_command(variant="   ")
    assert "--variant" in build_rag_evidence_command(variant="keyword-only")


def test_no_requested_stage_means_all_of_them():
    assert selected_stages([]) == SUITE_STAGES


def test_a_requested_stage_subset_keeps_the_pipeline_order():
    """순서가 흔들리면 생성이 끝나기 전의 정답집으로 검색이 돈다."""
    assert selected_stages([JUDGE_STAGE, GOLDEN_STAGE]) == (GOLDEN_STAGE, JUDGE_STAGE)


def test_an_unknown_stage_name_is_refused():
    """조용히 건너뛰면 사람은 돌렸다고 믿는데 그 단계는 돌지 않는다."""
    try:
        selected_stages(["없는단계"])
    except ValueError as error:
        assert "모르는 단계" in str(error)
    else:  # pragma: no cover - 거절하지 않으면 그 자체가 결함이다
        raise AssertionError("모르는 단계 이름을 거절해야 한다")


def test_an_unreadable_evidence_code_points_at_the_previous_stage():
    """손 쓸 곳이 달라 따로 말한다 — 2는 앞 단계를 봐야 한다."""
    reason = stage_failure_reason(
        "지표 측정", {"exit_code": EVIDENCE_UNREADABLE_EXIT_CODE, "output": "열지 못했다"}
    )

    assert "앞 단계" in reason


def test_a_passing_stage_has_no_reason():
    assert stage_failure_reason("골든셋 생성", {"exit_code": 0}) == ""


def test_the_suite_summary_names_every_failing_stage():
    reason = suite_failure_reason(
        [{"exit_code": 1, "output": "가"}, {"exit_code": 0}, {"exit_code": 2, "output": "나"}]
    )

    assert "골든셋 생성" in reason
    assert "지표 측정" in reason
    assert "RAG 증거 수집" not in reason
