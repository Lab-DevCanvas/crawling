"""
RAG 파이프라인의 지표 — **이 서비스가 하기로 한 일**을 재는 축.

역할/범위: 상위 결과에 실제로 표시된 공고 카드가 ① 신청할 수 있고 목적에도 맞는가,
② 마감됐거나 자격이 안 맞는 것을 보여 주지 않았는가, ③ 자격을 확인할 수 없는데 신청 가능으로
단정하지 않았는가, ④ 카드에 적은 핵심 정보가 원문과 맞는가를 잰다. 식별자 집합으로 재는
지표는 `rag.py`, 근거·사실·주장은 `rag_grounding.py`, 시간은 `rag_latency.py`가 소유한다.

## 왜 식별자 재현율·정밀도만으로는 부족한가

`rag.precision_at_k`는 "사람이 O로 표시한 것이 상위에 있는가"를 본다. 그런데 이 서비스가
약속한 것은 그보다 좁다 — **지금 신청할 수 있고, 내 조건에 맞고, 내가 찾던 목적에 맞는** 공고다.
O로 표시된 공고가 어제 마감됐으면 식별자 지표는 만점인데 사용자에게는 쓸모가 없다. 그 간격을
재는 것이 이 모듈이고, 그래서 입력이 식별자가 아니라 **카드 판정**이다.

## 왜 마감과 자격 불충족을 따로 세는가

합치면 "낡은 것을 보여 줬다"와 "조건을 안 걸렀다"가 한 숫자가 되는데, 고칠 곳이 다르다 —
전자는 신선도(원장 재조회·기간 판정), 후자는 조건 검사다. 값은 둘을 합친 노출률로 두고
**설명이 둘을 가른다**: 값 하나만 판정에 쓸 수 있고, 어느 쪽이든 사용자에게는 "신청할 수 없는
것이 떠 있다"로 같다.

## 왜 `unknown`을 불충족으로 세지 않는가

자격을 확인할 수 없는 것은 **잘못이 아니다** — 설계가 요구한 올바른 상태다(프로필에 소득이
없으면 `확인 필요`). 그것을 불충족으로 세면 이 지표가 정직한 안내를 벌하고, 조합은 모르는
것을 아는 척하는 방향으로 밀린다. 대신 **단정한 것**을 따로 센다
(`unverified_shown_as_applicable`) — 그쪽이 실제 결함이다.

## 이 모듈의 지표는 전부 기계 라벨에 의존한다

카드의 목적 적합·접수 상태·자격 판정은 모델이 원문에서 추출하고 코드가 날짜·조건을 비교한다.
그래서 선언이 `needs_human_review = true`를 달고 관문이 이 숫자로 회차를 막지 않는다 —
사람이 그리드에서 행을 보고 고치는 것이 그 라벨을 바로잡는 자리다.
"""

from __future__ import annotations

from collections.abc import Sequence

from src.core.services.evaluation.rag import CardJudgement, QuestionOutcome
from src.core.types.evaluation import MetricSpec, MetricValue


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _shown(outcome: QuestionOutcome, k: int) -> tuple[CardJudgement, ...]:
    """상위 k에 **실제로 표시된** 카드.

    돌려준 식별자가 아니라 카드를 쓰는 이유: 판정이 붙지 않은 식별자는 이 축에서 잴 것이
    없고, 그것을 적합으로도 부적합으로도 셀 수 없다. 표시 건수를 설명에 함께 적는 것이
    티켓의 요구(`3/5`처럼)이기도 하다.
    """
    seen: dict[str, CardJudgement] = {}
    for card in outcome.cards:
        # 같은 공고가 두 카드로 오면 하나로 접는다 — 사용자가 보는 것도 공고당 카드 하나다.
        seen.setdefault(card.item_id, card)
    return tuple(seen.values())[:k]


def top_fit_hit_rate(
    spec: MetricSpec, outcomes: Sequence[QuestionOutcome], *, k: int
) -> MetricValue:
    """맞는 공고가 있는 질문 중, 상위 k에 적합한 공고가 **하나 이상** 나온 질문의 비율.

    분모가 "맞는 공고가 있는 질문"인 이유: 맞는 공고가 애초에 없는 질문(빈 결과가 정답인
    질문 등)에서 아무것도 못 찾는 것은 옳은 동작이다. 그것을 분모에 넣으면 이 지표가
    `rag.empty_result_correctness`와 반대 방향으로 당긴다.

    적합의 정의는 셋을 모두 충족하는 것이다 — 목적 일치 · 접수 중 · 자격 충족
    (`CardJudgement.is_fit`). 그 정의를 여기서 다시 적지 않는다.
    """
    asked = [o for o in outcomes if not o.expects_empty and o.relevant]
    if not asked:
        return MetricValue(
            spec=spec, value=0.0, sample_size=0, detail={"사유": "맞는 공고가 있는 질문이 없다"}
        )
    missed: list[str] = []
    for outcome in asked:
        if not any(card.is_fit() for card in _shown(outcome, k)):
            missed.append(outcome.question_id)
    return MetricValue(
        spec=spec,
        value=(len(asked) - len(missed)) / len(asked),
        sample_size=len(asked),
        detail={"k": k, "적합한_공고가_상위에_없던_질문": sorted(missed)[:5]},
    )


def top_fit_ratio(spec: MetricSpec, outcomes: Sequence[QuestionOutcome], *, k: int) -> MetricValue:
    """상위 k에 표시된 카드 중 적합한 카드의 비율, 질문별 평균.

    위 지표와 **짝이다.** 위쪽은 "하나라도 찾았는가"(놓침)를, 이쪽은 "그 사이에 무관한 것이
    섞였는가"(섞임)를 본다. 하나만 재면 한쪽으로 치우친 조합이 이긴다 — 하나만 정확히
    내놓는 조합은 섞임 지표에서, 많이 내놓는 조합은 놓침 지표에서 이긴다.

    카드가 하나도 표시되지 않은 질문은 표본에서 빠진다 — 분모가 0이다.
    """
    scored: list[float] = []
    counts: dict[str, str] = {}
    for outcome in outcomes:
        if outcome.expects_empty:
            continue
        shown = _shown(outcome, k)
        if not shown:
            continue
        fit = sum(1 for card in shown if card.is_fit())
        scored.append(fit / len(shown))
        counts[outcome.question_id] = f"{fit}/{len(shown)}"
    return MetricValue(
        spec=spec,
        value=_mean(scored),
        sample_size=len(scored),
        detail={"k": k, "질문별_적합_표시건수": dict(sorted(counts.items())[:5])},
    )


def unavailable_exposure_rate(
    spec: MetricSpec, outcomes: Sequence[QuestionOutcome], *, k: int
) -> MetricValue:
    """상위 k에 표시된 카드 중 **신청할 수 없는** 것의 비율, 질문별 평균.

    분자는 마감된 카드와 자격이 불충족인 카드다. 설명이 둘을 가르는 이유는 머리말에 있다.
    `unknown`은 분자에 넣지 않는다 — 확인할 수 없는 것은 잘못이 아니다.
    """
    scored: list[float] = []
    closed_total = 0
    unmet_total = 0
    for outcome in outcomes:
        if outcome.expects_empty:
            continue
        shown = _shown(outcome, k)
        if not shown:
            continue
        closed = [card for card in shown if card.intake == "closed"]
        unmet = [card for card in shown if card.eligibility == "unmet"]
        # 같은 카드가 둘 다일 수 있으므로 식별자로 합집합을 잡는다 — 두 번 세면 비율이 1을
        # 넘을 수 있고, 1을 넘는 "비율"은 읽는 사람이 지표가 깨진 것으로 본다.
        offending = {card.item_id for card in closed} | {card.item_id for card in unmet}
        scored.append(len(offending) / len(shown))
        closed_total += len(closed)
        unmet_total += len(unmet)
    return MetricValue(
        spec=spec,
        value=_mean(scored),
        sample_size=len(scored),
        detail={"k": k, "마감_노출": closed_total, "자격_불충족_노출": unmet_total},
    )


def unverified_shown_as_applicable(
    spec: MetricSpec, outcomes: Sequence[QuestionOutcome], *, k: int
) -> MetricValue:
    """자격을 **확인할 수 없는데** `신청 가능`으로 확정 표시한 카드의 비율.

    분모는 자격이 `unknown`인 표시 카드다 — 자격이 확인된 카드를 신청 가능으로 표시하는 것은
    옳은 동작이므로 분모에 들어가면 이 지표가 정상 동작에 희석된다.

    이것이 이 서비스의 가장 비싼 거짓이다: 사용자가 신청 가능으로 읽고 준비했는데 자격이
    안 맞으면, 틀린 정보보다 더 큰 비용을 사용자가 치른다. 그래서 `unknown`을 불충족으로
    세지 않는 대신 이 지표를 따로 둔다.
    """
    unknown_cards = [
        card
        for outcome in outcomes
        if not outcome.expects_empty
        for card in _shown(outcome, k)
        if card.eligibility == "unknown"
    ]
    if not unknown_cards:
        return MetricValue(
            spec=spec,
            value=0.0,
            sample_size=0,
            detail={"사유": "자격을 확인할 수 없는 표시 카드가 없다"},
        )
    asserted = [card for card in unknown_cards if card.displayed_as_applicable]
    return MetricValue(
        spec=spec,
        value=len(asserted) / len(unknown_cards),
        sample_size=len(unknown_cards),
        detail={"k": k, "단정한_공고": sorted({card.item_id for card in asserted})[:5]},
    )


def card_field_error_rate(
    spec: MetricSpec, outcomes: Sequence[QuestionOutcome], *, k: int
) -> MetricValue:
    """표시한 핵심 정보 칸 중 원문과 다르거나 원문에서 확인할 수 없는 칸의 비율.

    **칸 단위**로 센다(질문별 평균이 아니다). 사용자가 보고 행동하는 것은 칸 하나이고,
    질문별로 평균하면 칸이 하나뿐인 카드의 오류가 칸 넷이 온전한 카드와 같은 무게를 갖는다.

    이 지표가 잡는 것은 **검색이 맞았는데 표시가 틀린** 경우다 — 식별자 지표는 전부 만점인데
    사용자가 틀린 마감일을 보고 지원 기회를 놓치는 자리이고, 그 상태는 다른 어느 지표에도
    나타나지 않는다. 칸 이름별 오류 수를 설명에 실어 어느 칸이 문제인지 가리킨다.
    """
    checks = [
        (card.item_id, check)
        for outcome in outcomes
        if not outcome.expects_empty
        for card in _shown(outcome, k)
        for check in card.field_checks
    ]
    if not checks:
        return MetricValue(
            spec=spec, value=0.0, sample_size=0, detail={"사유": "확인한 표시 항목이 없다"}
        )
    by_field: dict[str, int] = {}
    for _, check in checks:
        if not check.matches_source:
            by_field[check.field] = by_field.get(check.field, 0) + 1
    wrong = sum(by_field.values())
    return MetricValue(
        spec=spec,
        value=wrong / len(checks),
        sample_size=len(checks),
        detail={"k": k, "칸별_오류_수": dict(sorted(by_field.items()))},
    )
