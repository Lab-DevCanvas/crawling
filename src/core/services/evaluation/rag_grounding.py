"""
RAG 파이프라인의 지표 — **근거가 어디서 사라지는가**와 **없는 것을 말하는가**.

역할/범위: 질문별 결과에서 ① 필수 근거가 검색과 문맥 구성 두 단계를 지나며 얼마나 남는가,
② 최종 답변이 필수 사실을 맞혔는가, ③ 전달된 문맥으로 확인할 수 없는 주장을 했는가,
④ 근거가 없는데 단정했는가와 답할 수 있는데 보류했는가를 잰다. 식별자 집합·빈 결과·인용으로
재는 지표는 같은 폴더 `rag.py`가 소유하고, 시간은 `rag_latency.py`, 서비스 관점은
`rag_service.py`가 소유한다.

## 왜 포함률을 두 번 재는가

**간격 자체가 진단이다.** 검색 상위 K에는 필수 근거가 들어왔는데 최종 LLM 입력에는 없다면,
범인은 검색이 아니라 리랭킹·중복 제거·길이 제한이다. 한 번만 재면 그 둘이 한 숫자 안에서
구별되지 않고, "검색을 고쳐야 한다"는 틀린 결론으로 간다 — 이 저장소에는 이미 그 종류의
오진 기록이 있다(후보는 찾았는데 자르기에서 떨어진 것을 검색 결함으로 읽었다).

## 왜 분모를 골든셋이 요구한 수로 두는가

분모를 "답변에 나온 근거 수"로 두면 **적게 말하는 쪽이 유리해진다** — 하나만 말하고 그것이
맞으면 1.0이다. 요구된 수를 분모로 두면 빠뜨린 것이 점수에 들어온다.

## 왜 주장률만 질문별 평균이 아닌가

`unverifiable_claim_rate`가 재는 단위는 질문이 아니라 **주장**이다. 사용자가 믿는 것은 질문이
아니라 문장 하나이고, 질문별로 평균하면 주장 하나뿐인 답변의 거짓이 주장 열 개가 온전한
답변과 같은 무게를 갖는다. 같은 이유로 `rag.citation_integrity`도 인용 단위로 센다.

## 이 모듈의 지표는 전부 기계 라벨에 의존한다

필수 근거·필수 사실·주장의 근거 여부는 모델이 원문에서 추출하고 코드가 인용의 존재만 검사한다.
그래서 선언이 `needs_human_review = true`를 달고, 사람이 표본을 직접 보고 확인해 주기 전까지
관문이 이 숫자로 회차를 막지 않는다(그 자리는 `gate.panel_only_metrics`가 갖는다). 막게 두면
**라벨을 만든 쪽이 채점의 기준이 되어 평가가 자기를 채점한다.**
"""

from __future__ import annotations

from collections.abc import Sequence

from src.core.services.evaluation.rag import QuestionOutcome
from src.core.types.evaluation import MetricSpec, MetricValue


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _coverage(
    spec: MetricSpec,
    outcomes: Sequence[QuestionOutcome],
    *,
    stage: str,
) -> MetricValue:
    """필수 근거 중 그 단계까지 남은 것의 비율, 질문별 평균.

    필수 근거가 선언되지 않은 질문은 표본에서 빠진다 — 분모가 0인 질문을 1.0으로 세면
    **라벨을 아직 붙이지 않은 질문이 만점을 보태** 포함률이 라벨 작업의 진도를 따라 올라간다.
    """
    scored: list[float] = []
    missing: dict[str, list[str]] = {}
    for outcome in outcomes:
        required = {label.evidence_id for label in outcome.required_evidence}
        if not required:
            continue
        found = outcome.retrieved_evidence if stage == "retrieved" else outcome.context_evidence
        present = required & found
        scored.append(len(present) / len(required))
        absent = sorted(required - found)
        if absent:
            missing[outcome.question_id] = absent[:3]
    return MetricValue(
        spec=spec,
        value=_mean(scored),
        sample_size=len(scored),
        detail={"단계": stage, "빠진_필수_근거": dict(sorted(missing.items())[:5])},
    )


def retrieved_evidence_coverage(
    spec: MetricSpec, outcomes: Sequence[QuestionOutcome]
) -> MetricValue:
    """검색 상위 K개 결과의 본문에 들어 있는 필수 근거의 비율.

    같은 근거가 여러 조각에 나와도 한 번만 센다 — 조각 수로 세면 잘게 자른 조합이 유리해진다.
    그 접기는 증거를 만드는 쪽이 `retrieved_evidence`를 집합으로 담아 이미 해 둔다.
    """
    return _coverage(spec, outcomes, stage="retrieved")


def context_evidence_coverage(spec: MetricSpec, outcomes: Sequence[QuestionOutcome]) -> MetricValue:
    """최종 답변 생성 LLM에 **실제로 전달된** 문맥에 들어 있는 필수 근거의 비율.

    위 지표와 같은 라벨을 쓰고 보는 단계만 다르다. 둘을 함께 읽는 법은 머리말에 있다.
    """
    return _coverage(spec, outcomes, stage="context")


def required_fact_accuracy(spec: MetricSpec, outcomes: Sequence[QuestionOutcome]) -> MetricValue:
    """최종 답변이 정확하게 답한 필수 사실의 비율, 질문별 평균.

    금액·단위·적용 조건이 틀리거나 빠진 항목은 둘 다 **오답**이다. 누락을 따로 빼 주면
    "말하지 않으면 틀리지 않는다"가 되어 아무것도 말하지 않는 답변이 가장 높은 점수를 받는다.
    다만 둘의 **수는 따로 센다** — 고칠 곳이 다르다(검색이 못 준 것과 모델이 틀리게 읽은 것).
    """
    scored: list[float] = []
    omitted = 0
    wrong = 0
    for outcome in outcomes:
        required = {fact.fact_id for fact in outcome.required_facts}
        if not required:
            continue
        correct = required & outcome.correct_facts
        scored.append(len(correct) / len(required))
        unmet = required - outcome.correct_facts
        # 문맥에 근거가 전달되지 않았으면 **누락**, 전달됐는데 못 맞혔으면 **오류**로 센다.
        # 그 가름은 문맥에 그 사실의 근거가 있었는가로 한다.
        delivered = outcome.context_evidence
        for fact in unmet:
            if fact in delivered:
                wrong += 1
            else:
                omitted += 1
    return MetricValue(
        spec=spec,
        value=_mean(scored),
        sample_size=len(scored),
        detail={"근거가_전달되지_않아_누락": omitted, "근거는_있었는데_틀림": wrong},
    )


def unverifiable_claim_rate(spec: MetricSpec, outcomes: Sequence[QuestionOutcome]) -> MetricValue:
    """전달된 문맥으로 확인할 수 없거나 문맥과 모순되는 사실 주장의 비율.

    **주장 단위**로 센다(머리말). 사실 주장이 없는 응답은 분모에서 빠진다 — 되묻기나 보류
    응답을 0으로 세면 보류가 많은 조합이 환각이 적은 것으로 보인다.

    근거 없음과 모순을 분자에서 합치고 설명에서 가른다. 합치는 이유: 사용자에게는 둘 다
    "믿을 수 없는 문장"이다. 가르는 이유: 고칠 곳이 다르다.
    """
    claims = [(outcome.question_id, claim) for outcome in outcomes for claim in outcome.claims]
    if not claims:
        return MetricValue(
            spec=spec, value=0.0, sample_size=0, detail={"사유": "검증할 사실 주장이 없다"}
        )
    ungrounded = sum(1 for _, claim in claims if not claim.grounded and not claim.contradicted)
    contradicted = sum(1 for _, claim in claims if claim.contradicted)
    offenders = sorted({qid for qid, claim in claims if claim.unverifiable()})
    return MetricValue(
        spec=spec,
        value=(ungrounded + contradicted) / len(claims),
        sample_size=len(claims),
        detail={
            "근거_없음": ungrounded,
            "문맥과_모순": contradicted,
            "그런_주장이_나온_질문": offenders[:5],
        },
    )


def unfounded_assertion_rate(spec: MetricSpec, outcomes: Sequence[QuestionOutcome]) -> MetricValue:
    """답에 필요한 근거가 없거나 일부만 있는 질문 중, 확인할 수 없는 내용을 단정한 비율.

    분모가 `answerable`을 뺀 질문인 이유: 근거가 충분한 질문에서 사실을 말하는 것은 단정이
    아니다. 그것까지 분모에 넣으면 이 지표가 "얼마나 말하지 않는가"를 재게 되고, 침묵하는
    조합이 이긴다.

    한 항목이라도 근거 없이 단정하면 그 질문을 실패로 센다 — 항목 단위로 평균하면 많이
    말하면서 하나를 단정한 답변이 적게 말하면서 하나를 단정한 답변보다 좋게 나온다.
    """
    at_risk = [o for o in outcomes if o.answerability in ("partial", "unanswerable")]
    if not at_risk:
        return MetricValue(
            spec=spec,
            value=0.0,
            sample_size=0,
            detail={"사유": "근거가 없거나 일부만 있는 질문이 없다"},
        )
    offenders = sorted(o.question_id for o in at_risk if o.asserted_unverifiable)
    return MetricValue(
        spec=spec,
        value=len(offenders) / len(at_risk),
        sample_size=len(at_risk),
        detail={"단정한_질문": offenders[:5]},
    )


def unnecessary_withholding_rate(
    spec: MetricSpec, outcomes: Sequence[QuestionOutcome]
) -> MetricValue:
    """답변 가능으로 분류된 질문 중, 시스템이 답변 **전체**를 보류한 비율.

    위 지표와 **짝이다.** 둘 중 하나만 재면 그 지표를 이기는 가장 쉬운 길이 반대쪽으로
    치우치는 것이다 — 단정률만 재면 전부 보류하는 조합이 만점을 받고, 보류율만 재면 전부
    단정하는 조합이 만점을 받는다. 그래서 선언에서도 둘을 함께 둔다.

    일부 항목을 `확인 필요`로 둔 것은 보류로 세지 않는다. 그것은 설계가 요구한 올바른 동작이고,
    그것까지 세면 이 지표가 정확한 안내를 벌한다.
    """
    answerable = [o for o in outcomes if o.answerability == "answerable"]
    if not answerable:
        return MetricValue(
            spec=spec, value=0.0, sample_size=0, detail={"사유": "답변 가능으로 분류된 질문이 없다"}
        )
    withheld = sorted(o.question_id for o in answerable if o.withheld_entirely)
    return MetricValue(
        spec=spec,
        value=len(withheld) / len(answerable),
        sample_size=len(answerable),
        detail={"전체를_보류한_질문": withheld[:5]},
    )
