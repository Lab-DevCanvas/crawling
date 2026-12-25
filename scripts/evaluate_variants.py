"""조합을 **갈아끼워 돌리는** 진입점. 판정은 사람이 한다.

실행:
    python scripts/evaluate_variants.py --variants baseline
    python scripts/evaluate_variants.py --variants baseline keyword-only --dataset sample-labelled
    python scripts/evaluate_variants.py --variants baseline --limit 20 --output 회차.json --summary

로직: `scripts/orchestration/evaluation.py`. **질문 묶음은 선언이 고른다**
(`pipelines/evaluation_datasets.toml`) — 저장소의 정답집이거나 파일로 받은 데이터셋이다. 기대
답이 적힌 질문만 지표를 재고, 없으면 나란히 놓기만 한다.

조합 하나만 적어도 된다. 한 회차에 하나를 돌리는 것이 기본 쓰임이고(무엇이 달라졌는지 보려면
회차를 나눠 돌리는 쪽이 읽기 쉽다), 여럿을 적으면 같은 질문으로 나란히 놓는다.
조합 조립은 `src/api/deps.py`의 `build_ai_search_service()`를 쓴다 — 요청 경로와 **같은 자리**다.
평가가 따로 조립하면 "평가에서 이긴 조합"과 "운영에서 도는 조합"이 다른 코드로 만들어진다.

**질문마다 공급자 호출이 일어나고 그것이 비용이다.** 그래서 예정 실행이 없고 사람이 돌린다.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.orchestration.evaluation import (  # noqa: E402
    EvaluationError,
    Question,
    comparison_problem,
    run_variants,
)
from scripts.orchestration.notifications import (  # noqa: E402
    Severity,
    WebhookTarget,
    notify,
)
from src.api.deps import build_ai_search_service  # noqa: E402
from src.core.services.evaluation.dataset_catalog import (  # noqa: E402
    DatasetDeclarationError,
    load_catalog,
)
from src.core.services.evaluation.datasets import (  # noqa: E402
    FILE_KINDS,
    REPOSITORY_KIND,
    DatasetError,
)
from src.core.types.ai_search import SearchCommand  # noqa: E402
from src.core.types.variant_round import VariantRound  # noqa: E402
from src.infra.db import get_batch_db  # noqa: E402
from src.shared.config import CRAWLING_ROOT, get_settings  # noqa: E402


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


def _questions(db, dataset_name: str) -> list[Question]:
    """선언이 고른 묶음을 읽어 회차가 쓰는 모양으로 바꾼다.

    **조립이 여기 있는 이유**: 저장소에서 읽는 방식은 저장소 구현이 필요하고, 파일에서 읽는
    방식은 순수 함수다. 도메인이 그 둘을 함께 알면 저장 기술을 알게 되므로, 끼우는 일은 배치
    진입점이 한다(이 저장소의 조립 규칙 그대로다).

    저장소 정답집에서는 판정(표)을 가져오지 않는다 — 그쪽은 아직 라벨이 아니라 사람이 만든
    질문 목록이고, 점수는 `scripts/evaluate_pipelines.py`가 같은 정답집으로 따로 계산한다.
    """
    declaration = load_catalog().get(dataset_name)
    if declaration.kind == REPOSITORY_KIND:
        from src.infra.repositories.golden_set_repository import GoldenSetRepository

        return [
            Question(id=question.id, text=question.text)
            for question in GoldenSetRepository(db).rag_questions()
        ]
    loader = FILE_KINDS[declaration.kind]
    return [
        Question(id=row.id, text=row.text, expected_ids=row.expected_ids, grades=row.grades)
        for row in loader(CRAWLING_ROOT / declaration.path)
    ]


def _summarize(record: dict[str, object], dataset_name: str) -> list[str]:
    """회차 하나를 사람이 한눈에 읽을 몇 줄로 줄인다.

    표 전체를 보내지 않는 이유: 받는 쪽에 길이 상한이 있고, 긴 표는 거기서 잘린다. 자세한 것은
    파일과 화면이 갖고, 알림은 **봐야 할 이유**만 말한다.
    """
    variants = record.get("variants")
    names = [str(name) for name in variants] if isinstance(variants, list) else []
    lines = [
        f"묶음: {dataset_name} · 질문 {record.get('questions', 0)}개",
        f"조합: {', '.join(names)}",
    ]
    scores = record.get("scores")
    if isinstance(scores, dict) and scores:
        for name, value in scores.items():
            lines.append(
                f"  {name}: 기대 {value['found']}/{value['expected_total']} 적중, "
                f"빈 답 기대 {value['correctly_empty']}/{value['empty_expected']}"
                + (f", 순위 점수 {value['ndcg']:.2f}" if value.get("ndcg") is not None else "")
            )
    else:
        lines.append("  기대 답이 붙은 질문이 없어 지표는 재지 않았다(나란히 보기만).")
    problem = comparison_problem(record)
    if problem:
        lines.append(f"  주의: {problem}")
    return lines


def _store(db, record: dict[str, object], dataset_name: str) -> None:
    """회차를 저장소에 남긴다 — 화면이 그것을 읽어 나란히 보여 준다."""
    from src.infra.repositories.variant_round_repository import VariantRoundRepository

    variants = record.get("variants")
    scores = record.get("scores")
    comparisons = record.get("comparisons")
    VariantRoundRepository(db).save(
        VariantRound(
            id=str(uuid4()),
            created_at=datetime.now(ZoneInfo("Asia/Seoul")),
            dataset=dataset_name,
            variants=tuple(str(name) for name in variants) if isinstance(variants, list) else (),
            questions=int(str(record.get("questions", 0) or 0)),
            scores=scores if isinstance(scores, dict) else {},
            problem=comparison_problem(record),
            comparisons=tuple(comparisons) if isinstance(comparisons, list) else (),
        )
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variants", nargs="+", required=True, help="돌릴 조합 이름(하나 이상)")
    parser.add_argument(
        "--dataset",
        default="",
        help="질문 묶음 이름. 비우면 선언의 기본값(pipelines/evaluation_datasets.toml)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="앞에서 이만큼만 묻는다. 0이면 전부 — 호출이 곧 비용이라 줄여 볼 수 있어야 한다",
    )
    parser.add_argument("--output", default="")
    parser.add_argument(
        "--summary",
        action="store_true",
        help="끝나면 요약을 알림으로 보낸다(주소가 없으면 조용히 꺼진다)",
    )
    parser.add_argument(
        "--no-store",
        action="store_true",
        help="회차를 저장소에 남기지 않는다. 기본은 남긴다 — 회차를 쌓아 견주는 것이 목적이다",
    )
    args = parser.parse_args(argv)

    db = get_batch_db()
    try:
        questions = _questions(db, args.dataset)
    except (DatasetError, DatasetDeclarationError) as exc:
        # **설정 오류만** 사유로 바꾼다. 다른 예외를 함께 삼키면 코드 결함이 "묶음을 읽을 수
        # 없다"로 보이고, 고치는 사람이 선언 파일을 들여다보며 시간을 쓴다.
        print(f"[evaluate_variants] 질문 묶음을 읽을 수 없다: {exc}", file=sys.stderr)
        return 2
    if args.limit > 0:
        questions = questions[: args.limit]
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
        comparison = run_variants(
            args.variants, questions, lambda name, q: _answer(services[name], q)
        )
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

    if not args.no_store:
        # **담기 실패가 회차를 실패시키지 않는다.** 회차는 이미 돌았고 호출 비용도 이미 썼다 —
        # 담지 못해서 다시 돌리면 비용을 두 번 쓴다. 사유를 말하고 넘어간다.
        try:
            _store(db, comparison, args.dataset or load_catalog().default)
            print("[evaluate_variants] 회차를 저장소에 남겼다")
        except Exception as exc:  # noqa: BLE001 - 사유만 말하고 회차는 성공으로 둔다
            print(
                f"[evaluate_variants] 회차를 남기지 못했다: {type(exc).__name__}", file=sys.stderr
            )

    if args.summary:
        # 보내기 실패가 회차를 실패시키지 않는다 — 회차는 이미 끝났고 비용도 이미 썼다.
        settings = get_settings()
        target = WebhookTarget.of(settings)
        dataset_name = args.dataset or load_catalog().default
        delivery = notify(
            target,
            "조합 시험 회차",
            _summarize(comparison, dataset_name),
            Severity.WARNING if problem else Severity.SUCCESS,
        )
        print(f"[evaluate_variants] 요약 알림: {delivery.value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
