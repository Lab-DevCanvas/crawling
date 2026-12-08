"""`scripts/evaluate_pipelines.py`·`scripts/promote_evaluation_baseline.py`의 계약 테스트.

역할/범위: 지표 계산과 판정은 `src/core/services/evaluation/`의 몫이라 여기서 다시 검증하지
않는다. 이 파일이 고정하는 것은 **두 진입점이 그 순수 로직을 어떻게 엮는가** — 증거 파일 →
회차 문서, 지난 회차 파일 → 연속 차단, 회차 문서 → 기준선 — 와 종료 코드다.

왜 종료 코드가 계약인가: 관문은 종료 코드로만 사람과 DAG에 말한다. 실패가 0으로 끝나면 아무도
멈추지 않고, 승격이 거절해야 할 때 0으로 끝나면 망가진 회차가 기준선이 된다.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.core.services.evaluation.records import DOCUMENT_VERSION

CRAWLING_ROOT = Path(__file__).resolve().parents[2]

SUCCESS_RATE = "collection.source_success_rate"


def _load_module(filename: str, alias: str):
    """`scripts/`는 패키지가 아니라 파일 경로로 직접 로드한다(scripts/checks/만 패키지다)."""
    path = CRAWLING_ROOT / "scripts" / filename
    spec = importlib.util.spec_from_file_location(alias, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def evaluate(monkeypatch):
    module = _load_module("evaluate_pipelines.py", "evaluate_pipelines_under_test")
    # 실제 .env를 프로세스 환경에 올리면 되돌릴 수 없고 뒤의 테스트로 샌다.
    monkeypatch.setattr(module, "load_env_file", lambda: None)
    # RAG 정답집은 이제 **데이터베이스**에서 온다. 기본을 빈 집합으로 두어 이 시험들이 저장소에
    # 붙지 않게 한다 — 정답집이 필요한 시험은 각자 대역을 덮어쓴다.
    monkeypatch.setattr(module, "_rag_golden_set", lambda: ())
    # 회차를 **데이터베이스에도** 담는 자리를 대역으로 바꾼다. 그 자리는 실패를 삼키므로
    # 저장소가 없어도 시험은 통과했지만, 통과하기까지 접속 시간제한(30초)을 통째로 기다렸다 —
    # 이 파일의 시험 여섯이 그렇게 **한 회차에 3분 넘게** 쓰고 있었다. 담는 동작 자체는 아래
    # "회차를 데이터베이스에 담는다" 절이 대역 저장소로 직접 본다.
    stacked: list[dict[str, Any]] = []
    module.real_stack_round = module._stack_round
    monkeypatch.setattr(module, "_stack_round", lambda **passed: stacked.append(passed))
    module.stacked_rounds = stacked
    return module


@pytest.fixture
def promote():
    return _load_module("promote_evaluation_baseline.py", "promote_baseline_under_test")


def _sources(dead: int = 0) -> dict[str, Any]:
    """열세 소스. 앞의 `dead`개는 목록은 보였으나 하나도 저장하지 못했다."""
    entries = []
    for index in range(13):
        stored = 0 if index < dead else 10
        entries.append(
            {
                "source": f"source-{index}",
                "listed": 10,
                "stored": stored,
                "inspected": stored,
                "required_fields": ["title"],
                "filled": {"title": stored},
                "duplicates": 0,
                "freshness_lag_hours": [1.0, 1.0],
            }
        )
    return {"sources": entries}


def _write(path: Path, body: dict[str, Any]) -> Path:
    """증거 파일. 모은 시각을 따로 말하지 않으면 **지금** 모은 것으로 둔다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    stamped = {"gathered_at": datetime.now(UTC).isoformat(), **body}
    path.write_text(json.dumps(stamped, ensure_ascii=False), encoding="utf-8")
    return path


def _run(evaluate, tmp_path: Path, observations: Path, *extra: str, pipeline: str = "collection"):
    return evaluate.main(
        [
            "--pipeline",
            pipeline,
            "--observations",
            str(observations),
            "--output",
            str(tmp_path / "runs"),
            "--baseline-dir",
            str(tmp_path / "baseline"),
            *extra,
        ]
    )


def _only_run_file(tmp_path: Path) -> dict[str, Any]:
    files = list((tmp_path / "runs").glob("*-collection.json"))
    assert len(files) == 1
    return json.loads(files[0].read_text(encoding="utf-8"))


def test_collection_run_writes_document_and_exits_zero(evaluate, tmp_path, capsys):
    observations = _write(tmp_path / "obs.json", _sources())

    code = _run(evaluate, tmp_path, observations)

    assert code == 0
    document = _only_run_file(tmp_path)
    assert document["pipeline"] == "collection"
    assert document["document_version"] == DOCUMENT_VERSION
    assert document["status"] in {"pass", "warn"}
    assert SUCCESS_RATE in document["metrics"]
    assert SUCCESS_RATE in capsys.readouterr().out


def test_raising_metric_is_left_out_and_run_fails_naming_it(
    evaluate, tmp_path, monkeypatch, capsys
):
    def boom(spec, observations):
        raise RuntimeError("계산 실패")

    monkeypatch.setitem(evaluate.registry.COLLECTION_METRICS, SUCCESS_RATE, boom)
    observations = _write(tmp_path / "obs.json", _sources())

    code = _run(evaluate, tmp_path, observations)

    assert code == 1
    document = _only_run_file(tmp_path)
    assert SUCCESS_RATE not in document["metrics"]
    assert any(SUCCESS_RATE in failure for failure in document["failures"])
    assert "계산 실패" in capsys.readouterr().out


def test_pipeline_outside_declaration_is_rejected(evaluate, tmp_path):
    observations = _write(tmp_path / "obs.json", _sources())

    with pytest.raises(SystemExit) as excinfo:
        _run(evaluate, tmp_path, observations, pipeline="not-a-pipeline")

    assert excinfo.value.code == 2
    assert not (tmp_path / "runs").exists()


def test_unreadable_observations_exit_without_writing_a_run(evaluate, tmp_path):
    code = _run(evaluate, tmp_path, tmp_path / "missing.json")

    assert code == 2
    assert not (tmp_path / "runs").exists()


def test_failing_run_returns_one(evaluate, tmp_path):
    # 소스 하나뿐이면 모든 지표가 최소 표본에 못 미친다 — 덮개가 비면 실패여야 한다.
    observations = _write(tmp_path / "obs.json", {"sources": _sources()["sources"][:1]})

    assert _run(evaluate, tmp_path, observations) == 1
    assert _only_run_file(tmp_path)["status"] == "fail"


def test_second_run_reads_breached_from_the_first_run_file(evaluate, tmp_path):
    _write(
        tmp_path / "baseline" / "collection.json",
        {"metrics": {SUCCESS_RATE: {"value": 1.0, "sample_size": 13}}},
    )
    observations = _write(tmp_path / "obs.json", _sources(dead=2))

    first = _run(evaluate, tmp_path, observations)
    assert first == 0
    assert _only_run_file(tmp_path)["breached"] == [SUCCESS_RATE]

    second = _run(evaluate, tmp_path, observations)
    assert second == 1
    assert any("연속 두 회차" in line for line in _only_run_file(tmp_path)["failures"])


def _run_document(**overrides: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "document_version": DOCUMENT_VERSION,
        "pipeline": "collection",
        "measured_at": "2026-11-08T00:00:00+00:00",
        "commit": "abc1234",
        "status": "pass",
        "metrics": {
            SUCCESS_RATE: {"value": 1.0, "sample_size": 13, "detail": {"메모": "버려진다"}},
        },
    }
    document.update(overrides)
    return document


def _promote(promote, tmp_path: Path, document: dict[str, Any], pipeline: str = "collection"):
    run = _write(tmp_path / "run.json", document)
    return promote.main(
        [
            "--pipeline",
            pipeline,
            "--run",
            str(run),
            "--baseline-dir",
            str(tmp_path / "baseline"),
        ]
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"pipeline": "rag"},
        {"status": "fail"},
        {"commit": "unknown"},
        {"document_version": DOCUMENT_VERSION + 1},
    ],
    ids=["pipeline", "fail-status", "unknown-commit", "document-version"],
)
def test_promote_refuses_and_writes_nothing(promote, tmp_path, capsys, overrides):
    code = _promote(promote, tmp_path, _run_document(**overrides))

    assert code == 1
    assert "승격하지 않았다" in capsys.readouterr().err
    assert not (tmp_path / "baseline").exists()


def test_promote_writes_baseline_with_value_and_sample_size_only(promote, tmp_path):
    assert _promote(promote, tmp_path, _run_document()) == 0

    baseline = json.loads((tmp_path / "baseline" / "collection.json").read_text(encoding="utf-8"))
    assert baseline["commit"] == "abc1234"
    assert baseline["metrics"] == {SUCCESS_RATE: {"value": 1.0, "sample_size": 13}}


def test_rag_evidence_reads_stages_and_still_accepts_the_old_shape(evaluate):
    """옛 증거 파일이 새 키가 없다고 죽으면 이미 쌓인 회차를 다시 돌릴 수 없다."""
    old = {"questions": [{"question_id": "q-old", "returned": ["a"]}]}
    new = {
        "questions": [
            {
                "question_id": "q-new",
                "returned": ["a"],
                "answer_text": "답",
                "contexts": ["구절"],
                "stages": [{"name": "reranker", "entered": ["a", "b"], "left": ["a"]}],
            }
        ]
    }

    [before] = evaluate._rag_evidence(old)
    [after] = evaluate._rag_evidence(new)

    assert before.stages == () and before.answer_text is None
    assert after.stages[0].dropped() == frozenset({"b"})
    assert after.contexts == ("구절",)


def test_a_stage_name_outside_the_declaration_is_refused(evaluate):
    """통과시키면 `correct_answer_loss`가 저장소에 없는 단계 이름을 범인으로 지목한다."""
    body = {
        "questions": [{"question_id": "q", "returned": ["a"], "stages": [{"name": "없는단계"}]}]
    }

    with pytest.raises(ValueError, match="없는단계"):
        evaluate._rag_evidence(body)


def test_panel_only_questions_stay_out_of_the_gating_value(evaluate, monkeypatch):
    """`gating=false`를 넘기지 않으면 지표판 전용 질문이 전부 관문 값에 섞인다."""
    from src.core.types.golden import GoldenQuestion

    def _question(question_id: str, *, gating: bool) -> GoldenQuestion:
        return GoldenQuestion(
            id=question_id,
            text=question_id,
            expects_empty=False,
            gating=gating,
            relevant=frozenset({"a"}),
            irrelevant=frozenset(),
            unjudged=frozenset(),
        )

    monkeypatch.setattr(
        evaluate,
        "_rag_golden_set",
        lambda: [
            _question("gate-q", gating=True),
            _question("panel-q", gating=False),
        ],
    )

    outcomes = evaluate._rag_evidence(
        {
            "questions": [
                {"question_id": "gate-q", "returned": ["a"]},
                {"question_id": "panel-q", "returned": ["a"]},
            ]
        }
    )

    assert {outcome.question_id: outcome.gating for outcome in outcomes} == {
        "gate-q": True,
        "panel-q": False,
    }


def test_evidence_without_a_gathered_time_fails_the_run(evaluate, tmp_path, capsys):
    """언제의 사실인지 모르는 증거로는 지금을 판정할 수 없다."""
    path = tmp_path / "undated.json"
    path.write_text(json.dumps(_sources(), ensure_ascii=False), encoding="utf-8")

    assert _run(evaluate, tmp_path, path) == 1
    assert "`gathered_at`이 없다" in capsys.readouterr().out


def test_stale_evidence_fails_the_run(evaluate, tmp_path, capsys):
    """몇 주 묵은 파일로 낸 초록은 "나빠지지 않았다"가 아니라 "지금을 보지 않았다"다."""
    stale = datetime.now(UTC) - timedelta(hours=evaluate.STALE_AFTER_HOURS + 2)
    path = _write(tmp_path / "stale.json", {"gathered_at": stale.isoformat(), **_sources()})

    assert _run(evaluate, tmp_path, path) == 1
    assert "전에 모인 것이다" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# 회차를 데이터베이스에 담는다 — 화면이 읽을 자리
# ---------------------------------------------------------------------------
def test_a_finished_round_is_handed_to_the_store(evaluate, tmp_path):
    """담는 자리를 부르지 않으면 화면에 회차가 영원히 비어 있다 — 파일만 쌓인다."""
    observations = _write(tmp_path / "obs.json", _sources())

    _run(evaluate, tmp_path, observations)

    assert len(evaluate.stacked_rounds) == 1
    assert evaluate.stacked_rounds[0]["pipeline"] == "collection"


def test_the_store_writes_a_round_document(evaluate, tmp_path, fake_db, monkeypatch):
    """대역 저장소로 **실제 담는 경로**를 돌린다(위 시험들이 대역으로 바꾼 그 자리다)."""
    import src.infra.db as infra_db

    monkeypatch.setattr(infra_db, "get_batch_db", lambda: fake_db)
    observations = _write(tmp_path / "obs.json", _sources())
    _run(evaluate, tmp_path, observations)
    passed = evaluate.stacked_rounds[0]

    evaluate.real_stack_round(**passed)

    assert fake_db["evaluation_metric_rounds"].count_documents({}) == 1


def test_a_store_that_fails_does_not_fail_the_round(evaluate, tmp_path, monkeypatch, capsys):
    """담지 못해 예외가 올라오면 이미 재고 판정한 회차를 다시 돌리게 된다 — RAG에서는 비용이다."""
    import src.infra.db as infra_db

    def refuse():
        raise RuntimeError("저장소에 닿지 못했다")

    monkeypatch.setattr(infra_db, "get_batch_db", refuse)
    observations = _write(tmp_path / "obs.json", _sources())
    _run(evaluate, tmp_path, observations)

    evaluate.real_stack_round(**evaluate.stacked_rounds[0])

    assert "담지 못했다" in capsys.readouterr().err
