"""변형 둘을 같은 질문으로 돌려 나란히 놓는 진입점. 판정은 사람이 한다.

실행:
    python scripts/evaluate_variants.py --variants baseline keyword-only [--output <경로>]

로직: `scripts/orchestration/evaluation.py`. **질문은 데이터베이스에서** 온다 — 품질로 올라간
질문만 쓴다(초안은 아직 아무도 보지 않은 것이다).
조합 조립은 `src/api/deps.py`의 `build_ai_search_service()`를 쓴다 — 요청 경로와 **같은 자리**다.
평가가 따로 조립하면 "평가에서 이긴 조합"과 "운영에서 도는 조합"이 다른 코드로 만들어진다.

**질문마다 공급자 호출이 일어나고 그것이 비용이다.** 그래서 예정 실행이 없고 사람이 돌린다.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.orchestration.evaluation import (  # noqa: E402
    EvaluationError,
    Question,
    compare,
    comparison_problem,
)
from src.api.deps import build_ai_search_service  # noqa: E402
from src.core.types.ai_search import SearchCommand  # noqa: E402
from src.infra.db import get_batch_db  # noqa: E402


def _answer(service, question: Question) -> dict[str, object]:
    """질문 하나에 대한 그 조합의 답.

    실패를 **값으로** 담는다 — 예외로 올리면 변형 하나의 실패가 나머지 질문의 결과까지
    가져가고, 그러면 "어디까지 되고 어디서 깨졌는가"를 알 수 없다.
    """
    try:
        result = asyncio.run(service.search(SearchCommand(message=question.text)))
    except Exception as exc:  # noqa: BLE001 - 사유만 담고 다음 질문으로 넘어간다
        return {"error": type(exc).__name__}
    # 비교에 쓰는 것만 담는다. 답변 본문까지 담으면 사람이 읽을 수 없는 크기가 되고, 두 조합의
    # 차이는 **무엇을 골랐는가**에서 먼저 드러난다.
    return {
        "status": result.status,
        "count": len(result.results),
        "selected": [card.detail_id for card in result.results],
    }


def _questions(db) -> list[Question]:
    """정답집의 질문을 변형 비교가 쓰는 모양으로 바꾼다.

    판정(표)은 가져오지 않는다 — 변형 비교는 **나란히 놓는** 것이고 점수를 매기지 않는다. 점수는
    `scripts/evaluate_pipelines.py`가 같은 정답집으로 따로 계산한다.
    """
    from src.infra.repositories.golden_set_repository import GoldenSetRepository

    return [
        Question(id=question.id, text=question.text)
        for question in GoldenSetRepository(db).rag_questions()
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variants", nargs="+", required=True)
    parser.add_argument("--output", default="")
    args = parser.parse_args(argv)

    db = get_batch_db()
    questions = _questions(db)
    if not questions:
        # 빈 집합을 거절한다 — 질문이 없으면 비교가 "차이 없음"을 말하고, 그것은 두 변형이
        # 같다는 뜻으로 읽힌다. 아무것도 묻지 않은 것과 물었더니 같은 것은 다른 사실이다.
        print(
            "[evaluate_variants] 품질로 올라간 질문이 없다 — 작업대에서 질문을 올린 뒤에 돌릴 것",
            file=sys.stderr,
        )
        return 2
    services = {}
    try:
        for name in args.variants:
            # 평가 회차의 기록은 **평가로 표시한다.** 표시하지 않으면 조합 × 질문 수로
            # 곱해진 기록이 사람의 검색과 섞여, 실사용 집계가 전부 틀린다.
            services[name] = build_ai_search_service(db, name, trace_source="evaluation")
    except Exception as exc:  # noqa: BLE001 - 조립 실패는 설정 문제이므로 사유만 말한다
        print(f"[evaluate_variants] 조합을 조립할 수 없다: {exc}", file=sys.stderr)
        return 2

    try:
        comparison = compare(args.variants, questions, lambda name, q: _answer(services[name], q))
    except EvaluationError as exc:
        print(f"[evaluate_variants] {exc}", file=sys.stderr)
        return 2

    rendered = json.dumps(comparison, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(rendered, encoding="utf-8")
        print(f"[evaluate_variants] 비교표를 {args.output}에 썼다")
    else:
        print(rendered)

    problem = comparison_problem(comparison)
    if problem:
        # 실패로 두지 않는다 — 차이가 없는 것이 사실일 수도 있다. 다만 **의심할 이유**는 말한다.
        print(f"[evaluate_variants] 주의: {problem}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
