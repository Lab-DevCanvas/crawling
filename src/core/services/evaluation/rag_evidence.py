"""
RAG 증거 파일의 **모양** — 쓰는 쪽과 읽는 쪽의 유일한 해석 지점.

역할/범위: 질문 하나의 회차 결과를 증거 파일의 블록으로 바꾸고(`question_payload`), 그 블록과
정답집을 합쳐 지표의 입력으로 되돌린다(`outcome_from_payload`). 단계 관측의 모양은 같은 폴더
`stage_capture.py`가, 지표의 정의는 `rag.py`·`rag_grounding.py`·`rag_latency.py`·
`rag_service.py`가 소유한다.

## 왜 한 모듈이 양쪽을 갖는가

증거를 만드는 쪽과 재는 쪽이 각자 키를 적으면 **조용히 어긋난다.** 생산자가 `stage_calls`로
쓰고 판독자가 `calls`로 읽으면 예외도 경고도 없이 그 지표의 표본이 0이 되고, 0은 "느리지
않았다"나 "라벨이 없다"로 읽힌다 — 즉 **고장이 정상처럼 보인다.** 그래서 키를 적는 자리를
하나로 둔다.

## 무엇이 증거이고 무엇이 정답집인가 — 이 경계가 이 모듈의 핵심이다

**정답집이 소유하는 열**: 적합·부적합, 빈 결과 기대, 관문용 여부, 필수 근거, 필수 사실,
답변 가능성, 프로필. 회차가 자기 분모와 자기 정답을 들고 오면 **회차가 자기를 채점한다** — 적게
요구하는 회차가 높은 점수를 받는다.

**증거(회차)가 소유하는 열**: 돌려준 식별자, 인용, 답변 본문, 전달 문맥, 단계 관측,
단계 호출 시간, 사용자 응답 시간, 카드 판정, 주장, 찾은 근거, 맞힌 사실, 단정·보류 여부.
그 회차가 **실제로 한 일**이다 — 다시 돌리면 달라지는 것이 전부 이쪽이다.

경계가 애매해 보이는 둘을 적어 둔다. `retrieved_evidence`·`context_evidence`는 "**요구된**
근거 중 이 회차가 어느 것을 확보했나"라서 증거다 — 요구 목록은 정답집이 갖고, 그중 무엇이
들어왔는지는 회차가 만든 사실이다. `correct_facts`도 같다: 요구 목록은 정답집, 맞혔는지는 회차.

## 빠진 키를 0으로 채우지 않는다

옛 증거 파일에는 새 키가 없다. 없으면 **그 지표의 표본에서 빠진다** — 0으로 채우면 계측이
없던 회차가 가장 좋은 점수를 받고, 그것이 이 설계가 가장 경계하는 실패(아무것도 재지 않은 채
초록)의 지표 단위 판본이다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from src.core.services.evaluation import stage_capture
from src.core.services.evaluation.rag import (
    CardJudgement,
    Citation,
    Claim,
    FieldCheck,
    QuestionOutcome,
    ResponseTiming,
    StageCall,
)
from src.core.types.golden import GoldenQuestion


def _card_payload(card: CardJudgement) -> dict[str, Any]:
    return {
        "item_id": card.item_id,
        "purpose_match": card.purpose_match,
        "intake": card.intake,
        "eligibility": card.eligibility,
        "displayed_as_applicable": card.displayed_as_applicable,
        "field_checks": [
            {"field": check.field, "matches_source": check.matches_source}
            for check in card.field_checks
        ],
    }


def _card(payload: Mapping[str, Any]) -> CardJudgement:
    """카드 판정 하나를 읽는다.

    모르는 판정 값은 `unknown`으로 떨어뜨리지 **않는다** — 떨어뜨리면 라벨의 오타가 "확인할 수
    없었다"로 읽혀, 자격 판정이 깨진 회차가 정직한 회차처럼 보인다. 대신 그대로 싣고, 지표는
    자기가 아는 값만 세므로 오타는 어느 분자에도 들어가지 못한다.
    """
    return CardJudgement(
        item_id=str(payload["item_id"]),
        purpose_match=payload.get("purpose_match", "unknown"),
        intake=payload.get("intake", "unknown"),
        eligibility=payload.get("eligibility", "unknown"),
        displayed_as_applicable=bool(payload.get("displayed_as_applicable", False)),
        field_checks=tuple(
            FieldCheck(
                field=str(check["field"]),
                matches_source=bool(check["matches_source"]),
            )
            for check in payload.get("field_checks", ())
        ),
    )


def question_payload(outcome: QuestionOutcome) -> dict[str, Any]:
    """회차 결과 하나를 증거 파일의 블록으로 바꾼다.

    **정답집이 소유한 열은 싣지 않는다**(머리말의 표). 실으면 읽는 쪽이 둘 중 어느 것을
    믿어야 하는지가 생기고, 그 질문에 답이 하나뿐이려면 애초에 한쪽만 있어야 한다.
    """
    payload: dict[str, Any] = {
        "question_id": outcome.question_id,
        "returned": list(outcome.returned),
        "citations": [
            {"quote": citation.quote, "source_text": citation.source_text}
            for citation in outcome.citations
        ],
        "contexts": list(outcome.contexts),
        "stages": [stage_capture.stage_payload(stage) for stage in outcome.stages],
        "stage_calls": [
            {"stage": call.stage, "attempt": call.attempt, "elapsed_ms": call.elapsed_ms}
            for call in outcome.stage_calls
        ],
        "cards": [_card_payload(card) for card in outcome.cards],
        "claims": [
            {
                "text": claim.text,
                "grounded": claim.grounded,
                "contradicted": claim.contradicted,
            }
            for claim in outcome.claims
        ],
        "retrieved_evidence": sorted(outcome.retrieved_evidence),
        "context_evidence": sorted(outcome.context_evidence),
        "correct_facts": sorted(outcome.correct_facts),
        "asserted_unverifiable": outcome.asserted_unverifiable,
        "withheld_entirely": outcome.withheld_entirely,
    }
    if outcome.answer_text is not None:
        payload["answer_text"] = outcome.answer_text
    if outcome.timing is not None:
        payload["timing"] = {
            "first_answer_ms": outcome.timing.first_answer_ms,
            "complete_ms": outcome.timing.complete_ms,
        }
    return payload


def _timing(payload: Mapping[str, Any]) -> ResponseTiming | None:
    """응답 시각 블록. 없으면 None — 없는 것을 0으로 채우면 가장 빠른 회차가 된다."""
    block = payload.get("timing")
    if not isinstance(block, Mapping):
        return None
    return ResponseTiming(
        first_answer_ms=block.get("first_answer_ms"),
        complete_ms=block.get("complete_ms"),
    )


def outcome_from_payload(
    payload: Mapping[str, Any],
    gold: GoldenQuestion | None,
) -> QuestionOutcome:
    """증거 블록과 정답집을 합쳐 지표의 입력을 만든다.

    `gold`가 없으면(정답집에 없는 질문 id) 라벨 없이 남는다 — 그 질문은 정답집을 요구하는
    지표의 표본에서 저절로 빠지고, 요구하지 않는 지표(시간·인용·후보 유지율)에는 그대로 쓰인다.
    그렇게 두는 이유: 질문 하나가 정답집에서 빠진 것이 회차 전체를 막으면, 질문을 하나 버린
    날 아무 숫자도 나오지 않는다.

    단계 이름이 틀렸거나 순서가 뒤집혔으면 **숫자가 나오기 전에** 올린다. 통과시키면
    `correct_answer_loss`가 저장소에 없는 단계 이름을 범인으로 지목한다.
    """
    stages = tuple(stage_capture.stage_from_payload(stage) for stage in payload.get("stages", ()))
    problem = stage_capture.order_problem([stage.name for stage in stages])
    if problem is not None:
        raise ValueError(f"{payload['question_id']}의 단계 관측: {problem}")
    return QuestionOutcome(
        question_id=str(payload["question_id"]),
        returned=tuple(payload["returned"]),
        # --- 정답집이 소유하는 열 ---
        relevant=gold.relevant if gold else frozenset(),
        irrelevant=gold.irrelevant if gold else frozenset(),
        expects_empty=gold.expects_empty if gold else False,
        gating=gold.gating if gold else True,
        required_evidence=gold.required_evidence if gold else (),
        required_facts=gold.required_facts if gold else (),
        answerability=gold.answerability if gold else "answerable",
        # --- 회차가 소유하는 열 ---
        citations=tuple(
            Citation(quote=c["quote"], source_text=c["source_text"])
            for c in payload.get("citations", ())
        ),
        answer_text=payload.get("answer_text"),
        contexts=tuple(payload.get("contexts", ())),
        stages=stages,
        stage_calls=tuple(
            StageCall(
                stage=str(call["stage"]),
                attempt=int(call.get("attempt", 1)),
                elapsed_ms=float(call["elapsed_ms"]),
            )
            for call in payload.get("stage_calls", ())
        ),
        timing=_timing(payload),
        cards=tuple(_card(card) for card in payload.get("cards", ())),
        claims=tuple(
            Claim(
                text=str(claim.get("text", "")),
                grounded=bool(claim["grounded"]),
                contradicted=bool(claim.get("contradicted", False)),
            )
            for claim in payload.get("claims", ())
        ),
        retrieved_evidence=frozenset(payload.get("retrieved_evidence", ())),
        context_evidence=frozenset(payload.get("context_evidence", ())),
        correct_facts=frozenset(payload.get("correct_facts", ())),
        asserted_unverifiable=bool(payload.get("asserted_unverifiable", False)),
        withheld_entirely=bool(payload.get("withheld_entirely", False)),
    )


def outcomes_from_document(
    document: Mapping[str, Any],
    golden: Sequence[GoldenQuestion],
) -> list[QuestionOutcome]:
    """증거 파일 하나를 지표의 입력 목록으로 바꾼다."""
    labels = {question.id: question for question in golden}
    return [
        outcome_from_payload(entry, labels.get(entry["question_id"]))
        for entry in document["questions"]
    ]
