"""파이프라인 하나를 이미 모은 증거로 재고 판정하는 배치 진입점.

실행:
    python scripts/evaluate_pipelines.py --pipeline collection --observations <증거.json> [--budget]

## 왜 증거를 JSON 파일로 받는가 — 저장소를 직접 읽지 않는다

증거를 모으는 일(저장소 조회)과 재고 판정하는 일을 나눈다. 파일로 받으면 이 진입점은
데이터베이스 없이 돌고 시험되며, **판정을 낳은 증거가 그대로 남아** 같은 입력으로 같은 판정을
다시 낼 수 있다. 저장소에서 바로 읽으면 같은 회차를 한 시간 뒤에 다시 돌렸을 때 증거 자체가
달라져, 판정이 왜 그랬는지 재현할 길이 없다. 저장소에서 증거를 모으는 단계는 별도 작업이다.

## 증거 파일의 모양 (파이프라인마다 다르다)

- collection: `{"sources": [{"source", "listed", "stored", "required_fields", "filled",
  "duplicates", "freshness_lag_hours"}, ...]}` — 항목은 `SourceObservation`의 필드와 같다.
- indexing: `{"index": {"collected", "indexed", "lag_minutes"}}` — `IndexObservation`.
- refinement: `{"extracted": {<기록 id>: {<필드>: <추출값 또는 null>}}}` — **정답은 정답집에서
  가져온다.** 판정 목록(`FieldJudgement`)을 증거 파일이 직접 싣게 하면 정답을 회차가 정하는
  것이 되므로, 증거 파일에는 추출된 값만 둔다. 정답집에 있으나 `extracted`에 없는 기록은
  추출을 시도하지 않은 것이라 판정에서 뺀다. `null`은 추출기가 기권한 것이다.
- rag: `{"questions": [<질문 블록>, ...]}` — 블록의 키 목록을 **여기 다시 적지 않는다.**
  그 모양은 `src/core/services/evaluation/rag_evidence.py`가 소유하고, 쓰는 쪽(증거 생산자)과
  읽는 쪽이 같은 모듈을 쓴다. 두 곳에 적으면 조용히 어긋나고, 어긋남은 예외가 아니라 **표본
  0**으로 나타나 고장이 정상처럼 보인다.

  그 모듈이 지키는 경계: 적합·부적합·빈 결과 기대·관문용 여부·필수 근거·필수 사실·답변
  가능성은 **정답집**이 소유하고 증거 파일의 값을 쓰지 않는다. 증거 파일은 회차가 만들고 라벨은
  사람이 만든다 — 회차가 자기 라벨과 자기 분모를 함께 싣게 두면 회차가 자기 자신을 채점한다.
  정답집에 없는 질문 id는 라벨 없이 남아, 정답집을 요구하는 지표의 표본에서만 빠진다.

## 종료 코드

PASS·WARN은 0, FAIL은 1, 증거 파일을 읽지 못해 판정 자체를 못 한 경우는 2.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.env_file import load_env_file  # noqa: E402
from src.core.services.evaluation import (  # noqa: E402
    collection,
    gate,
    indexing,
    rag,
    rag_evidence,
    records,
    refinement,
    registry,
)
from src.core.types.evaluation import MetricSpec, MetricValue  # noqa: E402
from src.core.types.metric_round import MetricReading, MetricRound  # noqa: E402
from src.shared.config.evaluation_metrics import load_declaration  # noqa: E402
from src.shared.config.refinement_golden_set import load_refinement_golden_set  # noqa: E402

#: 증거가 이보다 오래되면 그 회차를 실패시킨다. `gather_evaluation_evidence.py`의 증거 창과
#: 같은 값이다 — 창이 30시간인 증거를 30시간 안에 쓰면, 판정이 보는 사실은 늘 "지금"에 닿는다.
#: 두 값이 어긋나면 "증거는 신선하다는데 판정은 낡았다"고 말하게 되므로 함께 본다.
STALE_AFTER_HOURS = 30

DEFAULT_OUTPUT = CRAWLING_ROOT / "evaluation" / "runs"
DEFAULT_BASELINE = CRAWLING_ROOT / "evaluation" / "baseline"


def _collection_evidence(raw: Mapping[str, Any]) -> list[collection.SourceObservation]:
    return [
        collection.SourceObservation(
            source=entry["source"],
            listed=entry["listed"],
            stored=entry["stored"],
            inspected=entry.get("inspected", 0),
            required_fields=tuple(entry.get("required_fields", ())),
            filled=dict(entry.get("filled", {})),
            duplicates=entry.get("duplicates", 0),
            freshness_lag_hours=list(entry.get("freshness_lag_hours", ())),
        )
        for entry in raw["sources"]
    ]


def _indexing_evidence(raw: Mapping[str, Any]) -> indexing.IndexObservation:
    body = raw["index"]
    return indexing.IndexObservation(
        collected=body["collected"],
        indexed=body["indexed"],
        lag_minutes=list(body.get("lag_minutes", ())),
    )


def _refinement_evidence(raw: Mapping[str, Any]) -> list[refinement.FieldJudgement]:
    extracted = raw["extracted"]
    judgements = []
    for record in load_refinement_golden_set():
        if record.record_id not in extracted:
            continue
        predicted = extracted[record.record_id]
        for name, gold in record.fields.items():
            judgements.append(
                refinement.FieldJudgement(
                    record_id=record.record_id,
                    field=name,
                    gold=gold,
                    predicted=predicted.get(name),
                )
            )
    return judgements


#: 이번 회차가 **실제로 쓴** 정답집의 상태. 정답집을 읽는 파이프라인에서만 채워진다.
_GOLDEN_STAMP: dict[str, object] | None = None


def _golden_stamp(questions) -> dict[str, object]:
    """회차 문서에 적을 정답집의 상태.

    **무엇을 적는가**: 읽은 시각, 질문 수, 관문용 수, 판정이 붙은 항목 수. 이것만으로도 두 회차가
    같은 정답집을 봤는지 알 수 있다. 질문 하나하나를 적지 않는 이유는 회차 문서가 커밋되는
    산출물이기 때문이다 — 정답집 전체는 덤프가 소유한다.
    """
    return {
        "read_at": datetime.now(UTC).isoformat(),
        "questions": len(questions),
        "gating_questions": sum(1 for q in questions if q.gating),
        "judged_items": sum(len(q.relevant) + len(q.irrelevant) for q in questions),
    }


def _rag_golden_set():
    """RAG 정답집 — **데이터베이스**에서 읽는다.

    파일이 아니라 저장소를 읽는 이유: 질문과 판정을 팀이 원격에서 함께 만들고, 파일은 그
    목적과 양립하지 않는다(docs/evaluation-workbench-plan.md 3절). 그래서 이 진입점은 RAG를
    잴 때 저장소가 필요하다 — 수집·색인·정제는 그대로 증거 파일만으로 돈다.

    여기서 import하는 이유: 모듈을 읽는 시점에 저장 기술을 끌고 오면 저장소 없이 도는
    파이프라인까지 그 의존에 묶인다.
    """
    from src.infra.db import get_batch_db
    from src.infra.repositories.golden_set_repository import GoldenSetRepository

    return GoldenSetRepository(get_batch_db()).rag_questions()


def _rag_evidence(raw: Mapping[str, Any]) -> list[rag.QuestionOutcome]:
    """증거 파일과 정답집을 합친다.

    합치는 **규칙**은 여기 적지 않는다 — `rag_evidence`가 소유한다. 쓰는 쪽과 읽는 쪽이 각자
    키를 적으면 조용히 어긋나고, 어긋남은 예외가 아니라 **표본 0**으로 나타나 고장이 정상처럼
    보인다. 이 함수에 남는 일은 정답집을 읽고 회차 문서에 적을 상태를 박는 것뿐이다.
    """
    questions = _rag_golden_set()
    # 회차 문서에 적을 상태를 **이때** 만든다. 나중에 다시 읽으면 그 사이에 사람이 매긴 판정이
    # 섞여, 적어 둔 상태가 실제로 쓴 정답집과 달라진다.
    global _GOLDEN_STAMP
    _GOLDEN_STAMP = _golden_stamp(questions)
    return rag_evidence.outcomes_from_document(raw, questions)


#: 파이프라인 -> (증거를 만드는 함수, 지표 등록 묶음). 다섯 번째 파이프라인은 여기에 한 줄이다.
_PIPELINES: dict[
    str, tuple[Callable[[Mapping[str, Any]], Any], Mapping[str, Callable[..., Any]]]
] = {
    "collection": (_collection_evidence, registry.COLLECTION_METRICS),
    "indexing": (_indexing_evidence, registry.INDEXING_METRICS),
    "refinement": (_refinement_evidence, registry.REFINEMENT_METRICS),
    "rag": (_rag_evidence, registry.RAG_METRICS),
}


def _commit() -> str:
    """측정한 커밋. 알 수 없으면 `unknown`.

    회차 결과에서는 커밋을 모르는 것이 치명적이지 않다 — 숫자는 여전히 읽히고 다음 회차가
    곧 덮는다. 기준선은 다르다: 어느 코드에서 나온 숫자인지 모르면 나중에 그 기준선이 고장난
    상태에서 얼어붙은 것인지 가릴 수 없으므로, 승격 스크립트가 `unknown`을 거절한다.
    """
    try:
        result = subprocess.run(  # noqa: S603 - 인자를 목록으로 넘긴다
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607
            capture_output=True,
            check=True,
            encoding="utf-8",
            cwd=CRAWLING_ROOT,
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return result.stdout.strip() or "unknown"


def _unimplemented(specs: Mapping[str, MetricSpec]) -> frozenset[str]:
    """선언에 있으나 구현이 없는 지표.

    검사기가 이 상태를 **예산이 필요한 지표에만** 허용한다(무예산 회차가 공급자를 부르지 않게
    하려고 구현을 일부러 붙이지 않는다). 그래서 여기 걸리는 것은 "아직 자리만 있는 심판"이고,
    관문은 그것을 실패가 아니라 경고로 남긴다.
    """
    return frozenset(name for name in specs if name not in registry.IMPLEMENTED)


def _measure(
    pipeline: str,
    evidence: Any,
    specs: Mapping[str, MetricSpec],
    *,
    budget_enabled: bool,
) -> dict[str, MetricValue]:
    """기대 집합의 지표를 전부 잰다. 예외를 낸 지표는 결과에서 **뺀다**.

    한 지표의 예외가 회차 전체를 죽이면 나머지 지표의 값도 함께 사라진다. 빼 두면 관문이
    "재지 못한 지표: <이름>"으로 실패시키므로 이름이 남고, 실패가 숨지 않는다.
    """
    expected = gate.expected_metrics(
        specs, budget_enabled=budget_enabled, unimplemented=_unimplemented(specs)
    )
    measured: dict[str, MetricValue] = {}
    for name, function in _PIPELINES[pipeline][1].items():
        if name not in expected:
            continue
        try:
            measured[name] = function(specs[name], evidence)
        except Exception as exc:  # noqa: BLE001 - 사유를 말하고 관문에 맡긴다
            print(f"[evaluate_pipelines] {name}을 재지 못했다: {type(exc).__name__}: {exc}")
    return measured


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _evidence_problems(raw: Mapping[str, Any], *, now: datetime) -> tuple[str, ...]:
    """증거 자체를 믿을 수 없는 사유.

    낡은 증거로 낸 초록은 "나빠지지 않았다"가 아니라 **"지금을 보지 않았다"**이고, 숫자는 그
    둘을 구별하지 못한다. 모은 시각이 아예 없는 것도 같은 층의 실패다 — 언제의 사실인지 모르는
    증거는 낡았는지도 알 수 없다.
    """
    stamp = raw.get("gathered_at")
    if not isinstance(stamp, str):
        return (
            "증거에 `gathered_at`이 없다 — 언제의 사실인지 모르는 증거로는 지금을 판정할 수 없다",
        )
    try:
        gathered = datetime.fromisoformat(stamp)
    except ValueError:
        return (f"증거의 `gathered_at`을 읽을 수 없다: {stamp}",)
    if gathered.tzinfo is None:
        gathered = gathered.replace(tzinfo=UTC)
    hours = (now - gathered).total_seconds() / 3600
    if hours > STALE_AFTER_HOURS:
        return (
            f"증거가 {hours:.0f}시간 전에 모인 것이다(한계 {STALE_AFTER_HOURS}시간) — "
            "증거를 다시 모은 뒤 판정할 것",
        )
    return ()


def _latest_run(output: Path, pipeline: str) -> dict[str, Any] | None:
    """같은 파이프라인의 가장 최근 회차 문서. 파일 이름이 날짜로 시작하므로 이름순이 시간순이다.

    같은 날 다시 돌리면 같은 파일을 덮어쓰므로, 그날의 이전 회차가 '지난 회차'로 읽힌다.
    """
    found = sorted(output.glob(f"*-{pipeline}.json")) if output.is_dir() else []
    return _read_json(found[-1]) if found else None


def _print_panel(
    measured: Mapping[str, MetricValue], verdict: gate.Verdict, destination: Path
) -> None:
    for name, value in sorted(measured.items()):
        print(f"{name}\t{value.value:g}\t(표본 {value.sample_size})")
    for line in verdict.failures:
        print(f"실패: {line}")
    for line in verdict.warnings:
        print(f"경고: {line}")
    print(f"판정: {str(verdict.status).upper()}  -> {destination}")


def _stack_round(
    *,
    pipeline: str,
    measured: Mapping[str, MetricValue],
    verdict: gate.Verdict,
    specs: Mapping[str, MetricSpec],
    measured_at: str,
    commit: str,
    budget_enabled: bool,
    variant: str,
) -> None:
    """회차를 데이터베이스에도 쌓는다 — 화면이 읽을 자리다.

    **실패를 삼킨다.** 회차는 이미 재고 판정했고 그 결과는 커밋되는 파일에 있다. 여기서
    예외를 올리면 "담지 못해서" 판정을 다시 돌리게 되고, RAG 회차에서 그것은 질문마다 공급자를
    다시 부르는 일이다. 어느 쪽이 원본인지는 `src/core/types/metric_round.py`가 정한다.

    저장 기술을 여기서 import하는 이유: 모듈을 읽는 시점에 끌고 오면 저장소 없이 도는
    파이프라인까지 그 의존에 묶인다(`_rag_golden_set`과 같은 판단).
    """
    panel = gate.panel_only_metrics(specs, review_confirmed=False)
    try:
        from src.infra.db import get_batch_db
        from src.infra.repositories.metric_round_repository import MetricRoundRepository

        MetricRoundRepository(get_batch_db()).save(
            MetricRound(
                id=f"{measured_at}-{pipeline}",
                created_at=datetime.fromisoformat(measured_at),
                pipeline=pipeline,
                variant=variant,
                status=str(verdict.status),
                readings=tuple(
                    MetricReading(
                        name=name,
                        value=value.value,
                        sample_size=value.sample_size,
                        detail=value.detail,
                        gating=name not in panel,
                    )
                    for name, value in sorted(measured.items())
                ),
                failures=verdict.failures,
                warnings=verdict.warnings,
                commit=commit,
                budget_enabled=budget_enabled,
                golden_set=dict(_GOLDEN_STAMP or {}),
            )
        )
    except Exception as exc:  # noqa: BLE001 - 담기 실패가 회차를 실패시키지 않는다(머리말)
        print(f"[evaluate_pipelines] 회차를 데이터베이스에 담지 못했다: {exc!r}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    load_env_file()
    declaration = load_declaration()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pipeline", required=True, choices=declaration.pipeline_order)
    parser.add_argument("--budget", action="store_true")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--baseline-dir", type=Path, default=DEFAULT_BASELINE)
    parser.add_argument("--observations", type=Path, required=True)
    args = parser.parse_args(argv)
    pipeline: str = args.pipeline

    now = datetime.now(UTC)
    try:
        raw = _read_json(args.observations)
        evidence = _PIPELINES[pipeline][0](raw)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"[evaluate_pipelines] 증거 파일을 읽을 수 없다: {exc!r}", file=sys.stderr)
        return 2

    specs = declaration.for_pipeline(pipeline)
    measured = _measure(pipeline, evidence, specs, budget_enabled=args.budget)

    baseline_path = args.baseline_dir / f"{pipeline}.json"
    stored_baseline = _read_json(baseline_path) if baseline_path.is_file() else {}
    baseline = records.baseline_values(stored_baseline)
    # 정제만 채점 규칙의 판을 갖는다. 다른 파이프라인의 숫자는 규칙이 아니라 세기에서 나오므로
    # 판을 달면 정제 규칙을 고칠 때 관계없는 기준선이 함께 무효가 된다.
    scorer_version = refinement.SCORER_VERSION if pipeline == "refinement" else None
    problems = list(_evidence_problems(raw, now=now))
    incomparable = records.incomparable_scorer(stored_baseline, scorer_version=scorer_version)
    if incomparable is not None:
        problems.append(incomparable)
    verdict = gate.judge(
        declared=specs,
        measured=measured,
        baseline=baseline,
        previous_breaches=records.previous_breaches(_latest_run(args.output, pipeline)),
        budget_enabled=args.budget,
        unimplemented=_unimplemented(specs),
        evidence_problems=tuple(problems),
        # **사람이 확인했다고 넘기지 않는다.** 기계가 만든 라벨에서 나오는 지표는 지표판에만
        # 오른다 — 라벨을 만든 쪽이 채점의 기준이 되면 평가가 자기를 채점한다. 확인하기로
        # 결정하는 날 바뀌는 것은 이 인자 하나다(`gate.panel_only_metrics`).
        review_confirmed=False,
    )

    measured_at = now.isoformat()
    document = records.run_document(
        pipeline=pipeline,
        measured=measured,
        verdict=verdict,
        measured_at=measured_at,
        commit=_commit(),
        budget_enabled=args.budget,
        scorer_version=scorer_version,
        golden_set=_GOLDEN_STAMP,
    )
    args.output.mkdir(parents=True, exist_ok=True)
    destination = args.output / f"{measured_at[:10]}-{pipeline}.json"
    destination.write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    _print_panel(measured, verdict, destination)
    _stack_round(
        pipeline=pipeline,
        measured=measured,
        verdict=verdict,
        specs=specs,
        measured_at=measured_at,
        commit=_commit(),
        budget_enabled=args.budget,
        variant=str(raw.get("variant", "")),
    )
    return 1 if verdict.status is gate.Status.FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
