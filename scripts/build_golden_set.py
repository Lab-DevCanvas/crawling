"""골든셋 생성 파이프라인의 배치 진입점 — 질문·후보·라벨을 만들어 데이터베이스에 담는다.

실행:
    python scripts/build_golden_set.py --dry-run              # 담지 않고 무엇을 할지만 본다
    python scripts/build_golden_set.py --questions-only       # 질문만 담는다(공급자 호출 0)
    python scripts/build_golden_set.py --limit 5              # 앞 5개 질문만
    python scripts/build_golden_set.py --candidates 10        # 질문당 후보 상한

로직: 판정은 `src/core/services/evaluation/golden_pipeline.py`, 질문 구성은
`golden_questions.py`, 후보 훑기는 `candidate_terms.py`, 뽑는 일은 Port 뒤에 있다
(`src/core/ports/golden_labeler.py`). 이 파일은 **조립**만 한다.

## 단계 — 무엇을 코드가 하고 무엇을 모델이 하는가

| # | 무엇 | 누가 |
|---|---|---|
| 1 | 기준 시각을 고정한다 | 코드 |
| 2 | 질문을 만든다(공통 x 프로필 + 맞춤 + 경계) | 코드(선언에서) |
| 3 | 후보를 **원본 원장에서** 훑는다 | 코드 |
| 4 | 공고 원문에서 조건·목적·근거를 뽑는다 | 모델 |
| 5 | 뽑은 조건을 프로필과 비교해 자격을 판정한다 | 코드 |
| 6 | 인용이 원문에 있는지 걸러내고 담는다 | 코드 |

**비교를 모델에게 넘기지 않는 이유**는 재현성이다 — 비교를 모델이 하면 같은 입력에 같은
판정이 나오지 않고, 그러면 회차 간 차이가 코드 탓인지 라벨 탓인지 가릴 수 없다.

## 후보를 현재 색인에서 뽑지 않는다

색인이 돌려주는 것에서 뽑으면 풀에는 **시스템이 이미 찾아내는 것만** 들어가고, 재현율이 1에
가깝게 시작해 올라갈 수 없다. 더 나쁘게는 **못 찾는 것이 구조적으로 보이지 않는다.** 그래서
원본 원장을 어휘로 훑는다 — 색인을 거치지 않으므로 색인 단계의 손실도 같은 자리에서 드러난다.

## 사람이 고친 것을 덮지 않는다

질문과 라벨 모두 사람이 손댄 것은 건너뛴다. 덮으면 사람이 한 일이 사라지고 같은 행을 또
고치게 된다 — 전수 확인이 불가능한 규모를 다루려고 이 파이프라인을 둔 것이므로, 사람의 손이
닿은 자리를 보존하는 것이 그 목적의 일부다. 건너뛴 수는 세어 보고한다.

## 호출이 비용이다

질문당 후보 수만큼 뽑기 호출이 일어난다(그리고 질문당 한 번 더). 무료 한도 안에서만 돌리기로
했으므로 `--limit`과 `--candidates`로 줄이고, 공급자가 거절하면 그 질문의 사유를 남기고
넘어간다 — 멈추면 앞에서 만든 라벨도 담기지 않는다.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

CRAWLING_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CRAWLING_ROOT))

from scripts.console import force_utf8_output  # noqa: E402

force_utf8_output()

from scripts.env_file import load_env_file  # noqa: E402
from src.core.ports.golden_labeler import GoldenLabelerPort  # noqa: E402
from src.core.services.evaluation.candidate_terms import extract_terms, rank  # noqa: E402
from src.core.services.evaluation.golden_pipeline import build_label  # noqa: E402
from src.core.services.evaluation.golden_questions import compose  # noqa: E402
from src.core.services.evaluation.profiles import EvaluationProfile, get_profiles  # noqa: E402
from src.core.types.evaluation_label import ItemLabelRecord  # noqa: E402
from src.core.types.golden import Candidate, Question, RequiredEvidence, RequiredFact  # noqa: E402
from src.core.types.golden_extraction import ExtractedLabel, ExtractedQuestionLabel  # noqa: E402

#: 후보의 출처 이름. 사람이 담은 후보와 **표에서 구별되어야** 한다 — 구별되지 않으면
#: "재현율이 좋아진 것이 검색이 나아진 것인가, 사람이 쉬운 것만 담은 것인가"를 가를 수 없다.
MACHINE_ADDER = "생성 파이프라인"

#: 질문당 후보 상한의 기본값. 호출이 비용이라 낮게 둔다 — 티켓은 10~20을 권한다.
DEFAULT_CANDIDATES = 12

#: 한 질문의 필수 근거 상한. 넘기면 분모가 커져 포함률이 구조적으로 낮아지고, 그 낮음이
#: 검색 탓으로 읽힌다.
MAX_EVIDENCE = 8


@dataclass
class Report:
    """한 회차가 한 일. 종료 코드와 보고가 이 값에서 나온다."""

    as_of: str = ""
    questions_written: int = 0
    questions_kept: int = 0
    candidates_written: int = 0
    labels_written: int = 0
    labels_kept: int = 0
    extractions: int = 0
    problems: list[str] = field(default_factory=list)


def profile_summary(profile: EvaluationProfile | None) -> str:
    """모델에게 넘기는 프로필 한 줄.

    구조를 그대로 넘기지 않는 이유: 넘기면 모델이 **자격까지 판정하려 들고**, 그 판정은
    코드가 할 일이다. 목적 적합성을 가리는 데 필요한 만큼만 준다.
    """
    if profile is None:
        return "프로필 없음"
    return profile.label


def _questions(limit: int) -> tuple[Question, ...]:
    composed = compose()
    return composed[:limit] if limit > 0 else composed


def _store_questions(repository, questions: tuple[Question, ...], report: Report) -> None:
    """질문을 담는다. **사람이 손댄 질문은 건너뛴다.**"""
    for question in questions:
        existing = repository.get(question.question_id)
        if existing is not None and (existing.verified_by or existing.origin == "human"):
            report.questions_kept += 1
            continue
        if existing is None:
            repository.add(question)
        else:
            # 사람이 매긴 판정은 질문 문서가 아니라 판정 컬렉션에 있으므로, 질문을 덮어도
            # 판정은 남는다. 그래도 문구가 바뀌면 그 판정의 뜻이 함께 바뀌므로, 바뀌지 않은
            # 질문은 덮지 않는다 — 덮으면 `updated_at`만 흔들려 최근 활동 목록이 쓸모를 잃는다.
            if existing.text != question.text or existing.intent != question.intent:
                repository.replace(question)
            else:
                report.questions_kept += 1
                continue
        report.questions_written += 1


def _candidate_pool(sweep, question: Question, limit: int):
    """질문의 낱말로 **원본 원장**을 훑어 후보를 고른다(머리말).

    낱말이 하나도 나오지 않으면 빈 목록이다 — 전체를 훑지 않는다. 훑으면 그 질문의 후보가
    원장의 앞쪽 몇 건이 되고, 그것은 질문과 무관한 풀이다.
    """
    terms = extract_terms(question.text)
    if not terms:
        return []
    matches = sweep.sweep(terms, limit_per_source=limit)
    return rank(matches, terms, limit=limit)


async def _extract(
    labeler: GoldenLabelerPort,
    *,
    question: Question,
    summary: str,
    source_text: str,
) -> ExtractedLabel | None:
    try:
        return await labeler.extract_golden_label(
            question=question.text,
            question_intent=question.intent,
            profile_summary=summary,
            source_text=source_text,
        )
    except Exception:  # noqa: BLE001 - 공급자 실패로 회차를 멈추지 않는다(머리말)
        return None


async def _extract_question(
    labeler: GoldenLabelerPort,
    *,
    question: Question,
    summary: str,
    evidence: tuple[str, ...],
) -> ExtractedQuestionLabel | None:
    try:
        return await labeler.extract_question_label(
            question=question.text,
            question_intent=question.intent,
            profile_summary=summary,
            evidence=evidence,
        )
    except Exception:  # noqa: BLE001 - 위와 같은 이유
        return None


def _required_facts(extracted: ExtractedQuestionLabel) -> tuple[RequiredFact, ...]:
    """기대값이 있는 사실만 남긴다.

    기대값이 없는 항목을 남기면 분모만 늘고 분자에는 영원히 들어가지 못해, 정답률이 라벨의
    빈칸을 따라 떨어진다 — 그 하락은 품질이 아니라 라벨의 상태를 말한다.
    """
    seen: set[str] = set()
    facts: list[RequiredFact] = []
    for fact in extracted.facts:
        fact_id = fact.fact_id.strip()
        if not fact_id or not fact.expected or fact_id in seen:
            continue
        seen.add(fact_id)
        facts.append(
            RequiredFact(fact_id=fact_id, description=fact.description, expected=fact.expected)
        )
    return tuple(facts)


def _required_evidence(labels: list[ItemLabelRecord]) -> tuple[RequiredEvidence, ...]:
    """목적에 맞는 공고의 **확인된 인용**만 필수 근거로 올린다.

    목적 불일치 공고의 근거를 올리면, 검색이 그 공고를 찾아야 포함률이 올라가는 모양이 된다 —
    그 공고는 애초에 제외되어야 하는 것이라 지표가 반대 방향으로 당긴다.

    식별자를 구절에서 결정적으로 만든다(`{항목}:{순번}`). 무작위로 만들면 회차마다 분모의
    이름이 바뀌어 어제의 라벨과 짝지을 수 없다.
    """
    evidence: list[RequiredEvidence] = []
    for label in labels:
        if label.purpose_match != "match":
            continue
        for index, quote in enumerate(label.quotes):
            evidence.append(
                RequiredEvidence(
                    evidence_id=f"{label.item_id}:{index}", item_id=label.item_id, quote=quote
                )
            )
    return tuple(evidence[:MAX_EVIDENCE])


async def _label_one_question(
    *,
    question: Question,
    pool,
    raw_reader,
    labeler: GoldenLabelerPort,
    report: Report,
) -> tuple[list[ItemLabelRecord], ExtractedQuestionLabel | None]:
    profiles = get_profiles()
    profile = profiles.get(question.profile_id or "")
    summary = profile_summary(profile)
    labels: list[ItemLabelRecord] = []
    for found in pool:
        source, native_id = found.item_id.split(":", 1)
        raw = raw_reader.find_raw_document(source, native_id)
        if raw is None:
            report.problems.append(f"{question.question_id}: 원본을 찾지 못했다 {found.item_id}")
            continue
        from src.core.services.refinement.text_extraction import extract_raw_text

        source_text = extract_raw_text(source, raw.get("data", raw))
        if not source_text.strip():
            # 본문이 비면 뽑을 것이 없고, 뽑은 척하면 **인용 없는 라벨**이 생긴다.
            report.problems.append(f"{question.question_id}: 본문이 비었다 {found.item_id}")
            continue
        extracted = await _extract(
            labeler, question=question, summary=summary, source_text=source_text
        )
        report.extractions += 1
        if extracted is None:
            report.problems.append(f"{question.question_id}: 뽑기 실패 {found.item_id}")
            continue
        if profile is None:
            # 프로필이 없으면 자격을 비교할 상대가 없다. 빈 프로필로 비교하면 모든 조건이
            # `확인 필요`가 되는데, 그것은 "프로필이 없다"와 "조건을 못 뽑았다"를 섞는다.
            report.problems.append(f"{question.question_id}: 프로필이 없어 자격을 재지 않았다")
        labels.append(
            build_label(
                question_id=question.question_id,
                item_id=found.item_id,
                label=extracted,
                profile=profile or next(iter(profiles.values())),
                source_text=source_text,
            )
        )
    evidence = tuple(quote for label in labels for quote in label.quotes)[:MAX_EVIDENCE]
    question_label = None
    if evidence:
        question_label = await _extract_question(
            labeler, question=question, summary=summary, evidence=evidence
        )
        report.extractions += 1
        if question_label is None:
            report.problems.append(f"{question.question_id}: 질문 단위 뽑기 실패")
    return labels, question_label


def main() -> None:
    parser = argparse.ArgumentParser(description="골든셋을 생성해 데이터베이스에 담는다")
    parser.add_argument("--limit", type=int, default=0, help="앞에서 몇 질문만. 0이면 전부")
    parser.add_argument("--candidates", type=int, default=DEFAULT_CANDIDATES)
    parser.add_argument(
        "--questions-only",
        action="store_true",
        help="질문만 담는다. 공급자 호출이 0이라 한도를 쓰지 않는다",
    )
    parser.add_argument("--dry-run", action="store_true", help="담지 않고 무엇을 할지만 센다")
    args = parser.parse_args()

    load_env_file()
    from src.api.deps import build_golden_labeler
    from src.infra.db import get_batch_db
    from src.infra.raw_document_reader import MongoRawDocumentReader
    from src.infra.repositories.golden_authoring_repository import (
        CandidateRepository,
        QuestionRepository,
    )
    from src.infra.repositories.item_label_repository import ItemLabelRepository
    from src.infra.repositories.raw_sweep_repository import RawSweepRepository

    report = Report(as_of=datetime.now(ZoneInfo("Asia/Seoul")).isoformat())
    questions = _questions(args.limit)
    db = get_batch_db()
    question_store = QuestionRepository(db)
    candidate_store = CandidateRepository(db)
    label_store = ItemLabelRepository(db)
    sweep = RawSweepRepository(db)
    raw_reader = MongoRawDocumentReader(db)

    if args.dry_run:
        print(f"[golden] 기준 시각 {report.as_of} / 질문 {len(questions)}건을 담을 것")
        for question in questions[:5]:
            pool = _candidate_pool(sweep, question, args.candidates)
            print(f"  {question.question_id}: 후보 {len(pool)}건")
        raise SystemExit(0)

    _store_questions(question_store, questions, report)
    if args.questions_only:
        print(
            f"[golden] 질문 {report.questions_written}건 담고 {report.questions_kept}건은"
            " 사람이 손댔거나 바뀌지 않아 건너뛰었다"
        )
        raise SystemExit(0)

    labeler = build_golden_labeler()
    for question in questions:
        pool = _candidate_pool(sweep, question, args.candidates)
        for found in pool:
            candidate_store.add(
                Candidate(
                    question_id=question.question_id,
                    item_id=found.item_id,
                    origin="machine",
                    added_by=MACHINE_ADDER,
                    title=found.title,
                    source=found.source,
                )
            )
            report.candidates_written += 1
        labels, question_label = asyncio.run(
            _label_one_question(
                question=question,
                pool=pool,
                raw_reader=raw_reader,
                labeler=labeler,
                report=report,
            )
        )
        for label in labels:
            if label_store.upsert(label):
                report.labels_written += 1
            else:
                report.labels_kept += 1
        if question_label is not None:
            # `replace`를 쓰는 이유: 질문에 열을 하나 더할 때 이 자리를 고치지 않아도 되고,
            # 빠뜨린 열이 **조용히 기본값으로 떨어지는** 일이 없다.
            question_store.replace(
                replace(
                    question,
                    required_evidence=_required_evidence(labels),
                    required_facts=_required_facts(question_label),
                    answerability=question_label.answerability,
                )
            )

    print(
        f"[golden] 기준 시각 {report.as_of}\n"
        f"[golden] 질문 {report.questions_written}건 담음 / {report.questions_kept}건 보존\n"
        f"[golden] 후보 {report.candidates_written}건 / 라벨 {report.labels_written}건 담음"
        f" / {report.labels_kept}건 보존 (사람이 손댄 것)\n"
        f"[golden] 뽑기 호출 {report.extractions}회 / 사유 {len(report.problems)}건"
    )
    for problem in report.problems[:20]:
        print(f"  - {problem}")
    if report.problems:
        # 사유가 있으면 종료 코드로 말한다. 조용히 0으로 끝내면 반쪽짜리 골든셋이 정상으로
        # 보이고, 그 골든셋으로 잰 숫자는 덮개가 줄어든 것을 품질로 보고한다.
        raise SystemExit(1)


if __name__ == "__main__":
    main()
