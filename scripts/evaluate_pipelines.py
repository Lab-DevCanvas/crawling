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
- rag: `{"questions": [{"question_id", "returned", "citations": [{"quote", "source_text"}],
  "answer_text", "contexts": [<구절 본문>], "stages": [{"name", "entered", "left",
  "elapsed_ms"}]}]}` — 뒤의 세 키는 선택이고 없는 옛 증거도 읽힌다.
  `relevant`·`irrelevant`·`expects_empty`는 **증거 파일의 값을 쓰지 않고** 정답집에서 질문 id로
  합친다. 증거 파일은 회차가 만들고 라벨은 사람이 만든다 — 회차가 자기 라벨을 함께 싣게
  두면 회차가 자기 자신을 채점하게 된다. 정답집에 없는 질문 id는 라벨 없이 남는다.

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
    records,
    refinement,
    registry,
)
from src.core.types.evaluation import MetricSpec, MetricValue  # noqa: E402
from src.shared.config.evaluation_metrics import load_declaration  # noqa: E402
from src.shared.config.golden_set import (  # noqa: E402
    load_rag_golden_set,
    load_refinement_golden_set,
)

DEFAULT_OUTPUT = CRAWLING_ROOT / "evaluation" / "runs"
DEFAULT_BASELINE = CRAWLING_ROOT / "evaluation" / "baseline"


def _collection_evidence(raw: Mapping[str, Any]) -> list[collection.SourceObservation]:
    return [
        collection.SourceObservation(
            source=entry["source"],
            listed=entry["listed"],
            stored=entry["stored"],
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


def _rag_evidence(raw: Mapping[str, Any]) -> list[rag.QuestionOutcome]:
    labels = {question.id: question for question in load_rag_golden_set()}
    outcomes = []
    for entry in raw["questions"]:
        gold = labels.get(entry["question_id"])
        outcomes.append(
            rag.QuestionOutcome(
                question_id=entry["question_id"],
                returned=tuple(entry["returned"]),
                relevant=gold.relevant if gold else frozenset(),
                irrelevant=gold.irrelevant if gold else frozenset(),
                expects_empty=gold.expects_empty if gold else False,
                citations=tuple(
                    rag.Citation(quote=c["quote"], source_text=c["source_text"])
                    for c in entry.get("citations", ())
                ),
                answer_text=entry.get("answer_text"),
                contexts=tuple(entry.get("contexts", ())),
                stages=tuple(
                    rag.StageObservation(
                        name=stage["name"],
                        entered=tuple(stage.get("entered", ())),
                        left=tuple(stage.get("left", ())),
                        elapsed_ms=stage.get("elapsed_ms"),
                    )
                    for stage in entry.get("stages", ())
                ),
            )
        )
    return outcomes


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
    expected = gate.expected_metrics(specs, budget_enabled=budget_enabled)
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

    try:
        evidence = _PIPELINES[pipeline][0](_read_json(args.observations))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"[evaluate_pipelines] 증거 파일을 읽을 수 없다: {exc!r}", file=sys.stderr)
        return 2

    specs = declaration.for_pipeline(pipeline)
    measured = _measure(pipeline, evidence, specs, budget_enabled=args.budget)

    baseline_path = args.baseline_dir / f"{pipeline}.json"
    baseline = records.baseline_values(_read_json(baseline_path)) if baseline_path.is_file() else {}
    verdict = gate.judge(
        declared=specs,
        measured=measured,
        baseline=baseline,
        previous_breaches=records.previous_breaches(_latest_run(args.output, pipeline)),
        budget_enabled=args.budget,
    )

    measured_at = datetime.now(UTC).isoformat()
    document = records.run_document(
        pipeline=pipeline,
        measured=measured,
        verdict=verdict,
        measured_at=measured_at,
        commit=_commit(),
        budget_enabled=args.budget,
    )
    args.output.mkdir(parents=True, exist_ok=True)
    destination = args.output / f"{measured_at[:10]}-{pipeline}.json"
    destination.write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    _print_panel(measured, verdict, destination)
    return 1 if verdict.status is gate.Status.FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
