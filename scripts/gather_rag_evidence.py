"""RAG 증거를 모으는 배치 진입점 — **정답집 질문을 실제 검색에 돌려** 질문별 결과를 한 파일로 쓴다.

실행:
    python scripts/gather_rag_evidence.py --variant baseline
    python scripts/gather_rag_evidence.py --variant baseline --limit 5 --output 증거.json
    python scripts/gather_rag_evidence.py --variant keyword-only --gating-only

로직: 순수 변환은 `src/core/services/evaluation/rag_run.py`, 증거 파일의 키는
`src/core/services/evaluation/rag_evidence.py`, 프로필 선언은
`src/core/services/evaluation/profiles.py`. 이 파일은 **조립**만 한다 — 구체 구현을 만들어
순수 로직에 주입하는 자리다.

## 이 자리가 비어 있었다

판정 진입점(`scripts/evaluate_pipelines.py`)은 증거 파일을 받아 재고 판정만 한다. 수집·색인은
그 파일을 만드는 단계가 있어 숫자가 나왔지만 RAG는 없었고, 그래서 `--pipeline rag`는 종료 코드
2로 끝났다. 비어 있던 것이 이 진입점 하나다.

## 왜 운영과 같은 조립을 쓰는가

`src/api/deps.py`의 `build_ai_search_service()`로 조립한다 — 요청 경로와 **같은 자리**다. 평가가
따로 조립하면 "평가에서 이긴 조합"과 "운영에서 도는 조합"이 다른 코드로 만들어지고, 그 둘이
갈린 순간부터 평가의 숫자는 운영을 말하지 않는다.

다만 평가 회차만 **관측 기록기 둘을 끼운다**(단계별 후보, 공급자 호출 시간). 운영은 끼우지
않는다 — 메모리에 쌓이고 그 쓸모는 한 회차 안에서만 있다.

## 질문마다 공급자 호출이 일어나고 그것이 비용이다

그래서 예정 실행이 없고 사람이나 오케스트레이터가 누를 때만 돈다. `--limit`은 앞에서 몇 개만
물어 보는 길이다.

## 실패를 값으로 담는다

질문 하나가 깨진 것이 회차 전체를 가져가면 나머지 질문의 숫자도 사라진다. 사유를 모아 증거
파일에 함께 실어, 어느 질문이 왜 빠졌는지 남긴다.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.env_file import load_env_file  # noqa: E402
from src.api.deps import build_ai_search_service  # noqa: E402
from src.core.services.evaluation import rag_evidence  # noqa: E402
from src.core.services.evaluation.profiles import get_profiles  # noqa: E402
from src.core.services.evaluation.rag_run import (  # noqa: E402
    ItemFacts,
    ItemLabel,
    build_outcome,
)
from src.core.services.evaluation.registry import TOP_K  # noqa: E402
from src.core.services.evaluation.stage_capture import CallCollector, StageCollector  # noqa: E402
from src.core.services.refinement.text_extraction import extract_raw_text  # noqa: E402
from src.core.types.ai_search import SearchCommand, SearchResult  # noqa: E402
from src.core.types.golden import GoldenQuestion  # noqa: E402
from src.infra.db import get_batch_db  # noqa: E402
from src.infra.raw_document_reader import MongoRawDocumentReader  # noqa: E402
from src.infra.repositories.activity_repository import ActivityRepository  # noqa: E402
from src.infra.repositories.golden_set_repository import GoldenSetRepository  # noqa: E402
from src.infra.repositories.item_label_repository import ItemLabelRepository  # noqa: E402
from src.shared.config import get_settings  # noqa: E402
from src.shared.config.variants import load_catalog  # noqa: E402

#: 증거 파일의 기본 자리. 판정 진입점이 `--observations`로 받는 경로와 같은 관례다.
DEFAULT_OUTPUT = CRAWLING_ROOT / "evaluation" / "observations" / "rag.json"


def _ledger_facts(
    activities: ActivityRepository,
    raw: MongoRawDocumentReader,
    detail_ids: tuple[str, ...],
) -> tuple[dict[str, str], dict[str, ItemFacts]]:
    """돌아온 공고의 **원장 사실**과 식별자 번역표.

    한 번의 조회로 둘이 함께 나온다 — 번역표를 따로 만들면 같은 문서를 두 번 읽는다.

    읽지 못한 공고는 **두 표 어디에도 넣지 않는다.** 넣으면 빈 사실이 "원장에 그 값이 없다"로
    읽혀 카드 대조가 전부 오류가 되고, 조회 실패가 품질 결함으로 보고된다.
    """
    translate: dict[str, str] = {}
    facts: dict[str, ItemFacts] = {}
    for detail_id in detail_ids:
        document = activities.find_by_id(detail_id)
        if document is None:
            continue
        source = str(document.get("source", ""))
        native_id = str(document.get("source_native_id", ""))
        # **원장이 그 이름을 이미 들고 있다.** `opportunity_id`가 `"{source}:{native_id}"`이고
        # 정제 배치도 그 키로 갱신한다 — 여기서 다시 조립하면 꼴이 갈릴 수 있고, 갈리면
        # 라벨과 판정이 같은 공고를 다른 항목으로 본다.
        item_id = str(document.get("opportunity_id") or "")
        if not item_id:
            if not source or not native_id:
                continue
            item_id = f"{source}:{native_id}"
        translate[detail_id] = item_id
        raw_document = raw.find_raw_document(source, native_id)
        body = ""
        if raw_document:
            body = extract_raw_text(source, raw_document.get("data", raw_document))
        facts[item_id] = ItemFacts(
            text=body,
            period_end=document.get("period_end"),
            benefits=tuple(document.get("benefits") or ()),
            source_url=document.get("detail_url"),
        )
    return translate, facts


def _labels(repository: ItemLabelRepository, question_id: str) -> dict[str, ItemLabel]:
    """생성 파이프라인이 만든 공고별 라벨. 없으면 빈 표다 — 그 질문의 카드는 `미상`으로 남는다."""
    return {
        record.item_id: ItemLabel(
            purpose_match=record.purpose_match,
            eligibility=record.eligibility,
            reason=record.reason,
        )
        for record in repository.list_for_question(question_id)
    }


def _ask(service, question: GoldenQuestion) -> tuple[SearchResult | None, float, str]:
    """질문 하나를 검색에 돌린다. 걸린 시간과 실패 사유를 함께 돌려준다.

    실패를 예외로 올리지 않는 이유는 머리말에 있다. 사유에 예외 **종류만** 담는다 — 본문에는
    공급자 응답이 섞일 수 있고, 그것은 증거 파일에 남을 값이 아니다.
    """
    profile = None
    if question.profile_id:
        declared = get_profiles().get(question.profile_id)
        if declared is None:
            # 선언에 없는 프로필 이름을 조용히 넘기면 **프로필 없이** 돌아가고, 그 회차는
            # "사용자마다 답이 같다"를 측정한 것이 된다.
            return None, 0.0, f"선언에 없는 프로필: {question.profile_id}"
        profile = declared.to_search_profile()
    started = time.monotonic()
    try:
        result = asyncio.run(service.search(SearchCommand(message=question.text, profile=profile)))
    except Exception as exc:  # noqa: BLE001 - 사유만 담고 다음 질문으로 넘어간다
        return None, (time.monotonic() - started) * 1000, type(exc).__name__
    return result, (time.monotonic() - started) * 1000, ""


def _timing(elapsed_ms: float):
    """첫 답변·완료 시각.

    **둘이 같은 값이다.** 이 서비스는 답변을 토큰 단위로 흘려보내지 않고 한 번에 내보내므로,
    사용자가 첫 글자를 보는 시점이 곧 전부를 보는 시점이다. 다른 값을 꾸며 넣지 않는다 —
    꾸미면 "첫 답변이 빠르다"는 거짓이 지표에 올라간다. 둘이 같다는 사실 자체가 보고할
    내용이고, 스트리밍을 도입하면 그때 갈린다.
    """
    from src.core.services.evaluation.rag import ResponseTiming

    return ResponseTiming(first_answer_ms=elapsed_ms, complete_ms=elapsed_ms)


def gather(*, variant: str, limit: int, gating_only: bool) -> dict[str, Any]:
    """한 회차의 증거를 만든다."""
    db = get_batch_db()
    golden = GoldenSetRepository(db).rag_questions()
    if gating_only:
        golden = tuple(question for question in golden if question.gating)
    if limit > 0:
        golden = golden[:limit]
    if not golden:
        raise SystemExit(
            "정답집에 품질로 올라간 질문이 없다 — 증거를 만들 질문이 없으면 회차가 재는 것이"
            " 없고, 빈 증거로 낸 통과는 '나빠지지 않았다'가 아니라 '보지 않았다'다"
        )

    stages = StageCollector()
    calls = CallCollector()
    service = build_ai_search_service(
        db, variant, stage_recorder=stages, call_recorder=calls, trace_source="evaluation"
    )
    activities = ActivityRepository(db)
    raw = MongoRawDocumentReader(db)
    label_store = ItemLabelRepository(db)

    questions: list[dict[str, Any]] = []
    problems: list[dict[str, str]] = []
    for question in golden:
        result, elapsed_ms, failure = _ask(service, question)
        if result is None:
            problems.append({"question_id": question.id, "reason": failure})
            continue
        detail_ids = tuple(card.detail_id for card in result.results)
        # **병합된 원본도 함께 옮긴다.** 판정은 원본에 붙고 결과는 대표에 붙으므로, 병합에서
        # 진 쪽의 이름을 모르면 그 원본에 매긴 정답이 결과에 영원히 나타나지 않는다.
        merged = tuple(
            duplicate.detail_id for card in result.results for duplicate in card.duplicate_sources
        )
        translate, facts = _ledger_facts(activities, raw, detail_ids + merged)
        # 사유는 **대표 식별자만** 센다. 병합된 원본을 못 읽은 것은 그 공고를 못 찾은 것이
        # 아니라 다른 이름으로 찾은 것이고, 그것까지 사유로 세면 정상 회차가 늘 빨갛다.
        unmapped = [detail_id for detail_id in detail_ids if detail_id not in translate]
        if unmapped:
            # 옮기지 못한 식별자는 어떤 라벨과도 맞지 않는다 — 그 질문의 재현율은 그만큼
            # 낮게 나오고, 그 낮음이 품질 탓인지 조회 실패 탓인지 사유 없이는 가릴 수 없다.
            problems.append(
                {
                    "question_id": question.id,
                    "reason": f"원장에서 찾지 못한 공고 {len(unmapped)}건",
                }
            )
        outcome = build_outcome(
            question,
            result,
            labels=_labels(label_store, question.id),
            facts=facts,
            item_ids=translate,
            stages=stages.stages(result.request_id),
            stage_calls=calls.calls(result.request_id),
            timing=_timing(elapsed_ms),
            top_k=TOP_K,
        )
        questions.append(rag_evidence.question_payload(outcome))

    return {
        # 판정이 신선도를 보는 열. 이름과 뜻은 수집·색인 증거와 같다.
        "gathered_at": datetime.now(UTC).isoformat(),
        "variant": variant,
        "questions": questions,
        "problems": problems,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="정답집 질문을 검색에 돌려 RAG 증거를 만든다")
    parser.add_argument("--variant", default="", help="돌릴 조합 이름. 비우면 그 기계의 기본값")
    parser.add_argument("--limit", type=int, default=0, help="앞에서 몇 질문만. 0이면 전부")
    parser.add_argument(
        "--gating-only",
        action="store_true",
        help="관문용 질문만. 지표판 전용 질문의 공급자 호출을 아끼는 길이다",
    )
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()

    load_env_file()
    # **빈 이름을 그대로 쓰지 않는다.** 빈 값은 "선언의 기본 조합"을 뜻하는데, 그것을 증거에
    # 적으면 어느 조합으로 쟀는지 모르는 회차가 된다 — 조합을 갈아끼워 견주는 것이 이 평가의
    # 목적이라, 이름이 비어 있으면 그 목적 자체가 성립하지 않는다.
    variant = args.variant.strip() or get_settings().search_variant.strip()
    if not variant:
        variant = load_catalog().default
    document = gather(variant=variant, limit=args.limit, gating_only=args.gating_only)

    output: Path = args.output or DEFAULT_OUTPUT
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
    )
    print(
        f"[gather-rag] 조합 {document['variant']} / 질문 {len(document['questions'])}건"
        f" / 사유 {len(document['problems'])}건 -> {output}"
    )
    if document["problems"]:
        # 사유가 있으면 **종료 코드로 말한다.** 조용히 0으로 끝내면 반쪽짜리 증거로 판정이
        # 돌고, 그 판정은 덮개가 줄어든 것을 품질 하락으로 보고한다.
        print("[gather-rag] 일부 질문이 빠졌다 — 사유는 증거 파일의 problems에 있다")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
