"""저장해 둔 검색 순위를 등급으로 다시 잰다. **모델도 저장소도 부르지 않아 비용이 없다.**

실행:
    python scripts/score_search_runs.py
    python scripts/score_search_runs.py --runs 새회차.json --compare decision-ranked scoped-candidates
    python scripts/score_search_runs.py --grades original

순위 파일은 `{"runs": {"조합": {"질문 id": ["공고 id", …]}}}` 모양이면 된다. `regraded`가 있으면
(`[질문, 공고, 고치기 전, 고친 뒤]`) `--grades original`로 고치기 전 등급으로도 잴 수 있다.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from statistics import fmean

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.orchestration.ranking import ndcg  # noqa: E402

RUNS = CRAWLING_ROOT / "logs/search-ranking-2026-12-25-results.json"
DATASET = CRAWLING_ROOT / "pipelines/datasets/search-graded-2026-12.jsonl"

#: 맞는 공고로 세는 가장 낮은 등급.
_FITS = 2
_DEPTH = 10
_RESAMPLES = 5000

Run = dict[str, list[str]]


def load_questions(path: Path) -> dict[str, dict]:
    lines = path.read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines if line.startswith("{")]
    return {row["id"]: row for row in rows}


def undo_regrading(questions: dict[str, dict], regraded: list[list]) -> None:
    """고친 등급을 되돌린다."""
    for question, item, before, _after in regraded:
        questions[question]["grades"][item] = before


def scores(run: Run, questions: dict[str, dict], split: str) -> dict[str, float]:
    """질문별 nDCG. 맞는 공고가 하나도 없는 질문은 잴 수 없어 뺀다."""
    found = {}
    for name, selected in run.items():
        question = questions.get(name)
        if question is None or question["split"] != split:
            continue
        if max(question["grades"].values(), default=0) < _FITS:
            continue
        value = ndcg(selected, question["grades"], depth=_DEPTH)
        if value is not None:
            found[name] = value
    return found


def precision(run: Run, questions: dict[str, dict], split: str) -> float:
    """상위 10건 가운데 맞는 공고의 비율. 10건을 못 채운 자리는 틀린 것으로 센다."""
    chosen = {n: s for n, s in run.items() if n in questions and questions[n]["split"] == split}
    return fmean(
        sum(questions[n]["grades"].get(item, 0) >= _FITS for item in selected[:_DEPTH]) / _DEPTH
        for n, selected in chosen.items()
    )


def difference(first: dict[str, float], second: dict[str, float]) -> tuple[float, float, float]:
    """두 조합에 모두 있는 질문의 평균 차이와 95% 구간."""
    gaps = [first[name] - second[name] for name in sorted(first.keys() & second.keys())]
    if not gaps:
        raise ValueError("두 조합에 함께 있는 질문이 없습니다.")
    draw = random.Random(0)
    means = sorted(fmean(draw.choices(gaps, k=len(gaps))) for _ in range(_RESAMPLES))
    return fmean(gaps), means[int(_RESAMPLES * 0.025)], means[int(_RESAMPLES * 0.975)]


def main() -> int:
    parser = argparse.ArgumentParser(description="저장한 검색 순위를 등급으로 잰다.")
    parser.add_argument("--runs", type=Path, default=RUNS)
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--grades", choices=("checked", "original"), default="checked")
    parser.add_argument("--compare", nargs=2, metavar=("앞", "뒤"))
    args = parser.parse_args()

    recorded = json.loads(args.runs.read_text(encoding="utf-8"))
    questions, runs = load_questions(args.dataset), recorded["runs"]
    if args.grades == "original":
        undo_regrading(questions, recorded.get("regraded", []))
    unknown = [name for name in args.compare or () if name not in runs]
    if unknown:
        print(f"순위 파일에 없는 조합: {', '.join(unknown)} (있는 것: {', '.join(runs)})")
        return 2

    for split in sorted({question["split"] for question in questions.values()}):
        print(f"\n[{split}]  질문 수 · nDCG@{_DEPTH} · 상위 {_DEPTH}건 중 적합")
        for name, run in runs.items():
            found = scores(run, questions, split)
            if found:
                fits = precision(run, questions, split)
                print(f"  {name:28} {len(found):3}  {fmean(found.values()):.3f}  {fits:.0%}")
        if args.compare:
            first, second = (scores(runs[name], questions, split) for name in args.compare)
            if first.keys() & second.keys():
                mean, low, high = difference(first, second)
                print(f"  {' − '.join(args.compare)}: {mean:+.3f} (95% {low:+.3f}~{high:+.3f})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
