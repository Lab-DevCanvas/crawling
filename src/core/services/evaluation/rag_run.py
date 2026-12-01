"""
검색 응답 하나를 **지표의 입력으로** 바꾼다 — 순수 로직.

역할/범위: 정답집 질문 하나, 그 질문으로 실제 돌린 검색 응답, 돌아온 공고의 원장 사실, 그리고
생성 파이프라인이 만든 공고별 라벨을 받아 `QuestionOutcome`을 만든다. 저장소도 공급자도 모르고,
그래서 데이터베이스 없이 검증된다. 증거 파일의 키는 같은 폴더 `rag_evidence.py`가, 지표의
정의는 `rag*.py`들이 소유한다.

## 왜 여기서 공급자를 한 번도 더 부르지 않는가

티켓의 지표는 "답변이 필수 사실을 맞혔는가", "주장이 문맥으로 확인되는가"처럼 **답변을 채점하는**
것처럼 보여서, 심판 모델을 한 번 더 부르는 설계로 가기 쉽다. 그런데 이 서비스의 검색 응답은
이미 그 채점에 필요한 것을 들고 온다 — 주장마다 인용 식별자가 붙고, 서버가 그 인용의 원문을
복원해 함께 돌려주며, 카드에는 자격 표시와 기간이 실려 있다. 그러므로 **대조만 하면 된다.**

대조로 끝내는 것이 공짜라서 고른 것이 아니다. 심판을 부르면 같은 증거에서 같은 숫자가 나오지
않고(모델이 흔들린다), 회차를 다시 돌릴 때마다 판정이 조금씩 달라져 **회귀와 잡음을 가릴 수
없게** 된다. 이 저장소는 그 가름을 관문의 전제로 삼았다.

판단이 필요한 둘만 남는다 — "이 공고가 질문의 목적에 맞는가"와 "이 사용자가 자격을 충족하는가".
그 둘은 **생성 파이프라인이 미리 라벨로 만들어 두고**, 이 모듈은 그 라벨을 읽는다. 그렇게 가른
이유는 티켓이 정한 역할 분담과 같다: 모델은 원문에서 조건을 뽑고, 코드는 날짜와 조건을 비교한다.

## 돌려받은 식별자를 **정답집의 이름으로** 옮긴다

검색이 돌려주는 `detail_id`는 정제 원장의 문서 식별자이고, 정답집·판정·후보가 항목을 가리키는
꼴은 `"{source}:{native_id}"`다. **두 이름 공간이 다르다.** 옮기지 않으면 재현율과 정밀도가
구조적으로 0이 된다 — 비교하는 두 집합이 영원히 교차하지 않으면서, 숫자는 "못 찾았다"로
읽힌다. 이 저장소가 반복해 찾아낸 "조용히 0" 부류이고, 증거 생산자가 없던 동안에는 드러날
자리가 없었다.

어느 쪽을 기준으로 삼는가는 설계가 이미 정했다 — 정답은 살아 있는 주소가 아니라 **보관된
원본**에 붙는다(공고가 닫히면 원장의 문서는 사라질 수 있고 그러면 정답이 가리킬 대상이
없어진다). 그래서 옮기는 방향은 원장 식별자 → 원본 식별자다.

카드 하나가 **여러 원본을 병합한 것**일 수 있다. 판정은 원본에 붙고 검색 결과는 대표 문서에
붙으므로, 병합에서 진 쪽에 매긴 정답은 대표의 이름만 보면 결과에 영원히 나타나지 않는다 —
재현율이 구조적으로 깎인다. 그래서 카드가 가리킬 이름을 고를 때 **그 질문이 실제로 판정한
이름을 먼저 쓴다.** 카드마다 이름은 하나뿐이라 상위 k의 자리 수는 늘지 않고(늘면 정밀도가
부풀려진다), 판정된 것이 있으면 그것이 선택된다.

옮길 수 없는 식별자는 **그대로 두고 사유로 남긴다.** 조용히 버리면 상위 k의 자리 수가 줄어
정밀도가 올라가고, 원장 조회가 실패한 회차가 가장 좋은 점수를 받는다.

## 접수 상태만 라벨을 쓰지 않는다

마감은 **움직인다.** 라벨을 만든 날 접수 중이던 공고가 회차를 돌리는 날 닫혀 있을 수 있고,
그때 라벨을 믿으면 "마감 공고를 노출했다"는 결함이 측정에서 사라진다. 그래서 접수 상태는
회차의 기준 시각과 카드의 기간을 **그 자리에서** 비교해 정한다.

## 주장이 근거하는지를 무엇으로 보는가

주장에 붙은 인용 식별자가 **전달된 인용 목록에 있고**, 그 인용의 원문 구절이 비어 있지 않으면
근거가 있는 것으로 센다. 인용이 하나도 붙지 않은 주장은 근거가 없는 것이다 — 생성 계약이 근거
없는 인사말·도입문을 주장에서 빼기로 했으므로, 인용 없는 주장이 남아 있다면 그것이 결함이다.

모순(`contradicted`)은 이 모듈이 판정하지 않는다. 문맥과 반대되는 말인지는 대조로 알 수 없고,
그것을 알려면 심판이 필요하다. **거짓으로 두고 그 사실을 적는다** — 참으로 꾸미면 모순이 전부
근거 없음으로 섞여, 고칠 곳이 다른 두 결함이 한 숫자가 된다.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from src.core.services.evaluation.rag import (
    CardJudgement,
    Citation,
    Claim,
    FieldCheck,
    QuestionOutcome,
    ResponseTiming,
    StageCall,
    StageObservation,
)
from src.core.types.ai_search import SearchResult
from src.core.types.golden import GoldenQuestion

#: 카드에 표시한 핵심 정보 중 **원문과 대조할 수 있는** 칸.
#:
#: 티켓은 마감일·신청 자격·지원 혜택·공고 링크 넷을 든다. 그중 신청 자격은 원문의 한 칸이
#: 아니라 여러 조건의 해석이라 문자열 대조가 성립하지 않는다 — 대조할 수 없는 것을 대조한
#: 척하면 그 칸의 오류율이 늘 0이 되고, 0은 "정확하다"로 읽힌다. 그래서 그 칸은 이 목록에
#: 없고, 자격의 정확성은 `unverified_shown_as_applicable`이 다른 방식으로 잡는다.
COMPARABLE_FIELDS = ("마감일", "지원혜택", "공고링크")


@dataclass(frozen=True)
class ItemLabel:
    """질문 하나에 대한 공고 하나의 라벨 — **생성 파이프라인이 만든다.**

    접수 상태를 담지 않는 이유는 머리말에 있다(마감은 움직인다).
    """

    purpose_match: Literal["match", "mismatch", "unknown"] = "unknown"
    eligibility: Literal["met", "unmet", "unknown"] = "unknown"
    #: 왜 그 판정인가. 지표는 읽지 않고 사람이 표에서 읽는다.
    reason: str = ""


@dataclass(frozen=True)
class ItemFacts:
    """원장이 말하는 공고 하나의 사실 — 카드의 표시를 대조할 상대.

    `text`는 필수 근거 구절이 그 공고 본문에 실제로 있는지 보는 데 쓴다. 비어 있으면 그 공고의
    근거는 **찾지 못한 것으로** 센다 — 본문을 읽지 못한 것을 포함으로 세면 포함률이 원장 조회
    실패를 따라 올라간다.
    """

    text: str = ""
    period_end: str | None = None
    benefits: tuple[str, ...] = ()
    source_url: str | None = None


def _normalize(value: str) -> str:
    """대조용 정규화 — 공백만 모은다.

    그보다 느슨하게 하면 "원문에 비슷한 말이 있다"를 통과시키고, 그것은 대조가 아니다.
    정규화를 지표의 일부로 보는 같은 판단이 정제 채점기에도 적혀 있다.
    """
    return " ".join(value.split())


def _intake(
    period_start: str | None,
    period_end: str | None,
    *,
    as_of: str,
) -> Literal["open", "before", "closed", "unknown"]:
    """기준 시각과 기간을 비교해 접수 상태를 정한다.

    날짜를 **문자열로** 비교한다. 이 저장소의 기간은 `YYYY-MM-DD` 꼴로 저장되고, 그 꼴에서는
    사전순이 시간순과 같다. 꼴이 다른 값이 오면 비교하지 않고 `unknown`으로 둔다 — 파싱을
    시도해 실패를 삼키면 **깨진 날짜가 '접수 중'으로 읽힌다.**
    """
    day = as_of[:10]
    if len(day) != 10:
        return "unknown"
    start = (period_start or "")[:10]
    end = (period_end or "")[:10]
    if end and len(end) == 10 and end < day:
        return "closed"
    if start and len(start) == 10 and start > day:
        return "before"
    if end and len(end) == 10:
        return "open"
    # 마감일을 모르는 공고(상시운영·기간 미상)는 `open`으로 세지 않는다. 세면 기간을 수집하지
    # 못한 공고가 전부 "신청할 수 있다"가 되고, 그 수집 결함이 품질 지표에서 보이지 않는다.
    return "unknown"


def _field_checks(card, facts: ItemFacts | None) -> tuple[FieldCheck, ...]:
    """카드가 표시한 칸을 원장과 대조한다.

    원장 사실이 없으면 **빈 목록**이다 — 대조하지 못한 것을 "맞았다"로 세면 카드 오류율이
    원장 조회 실패를 따라 좋아진다.
    """
    if facts is None:
        return ()
    checks: list[FieldCheck] = []
    checks.append(
        FieldCheck(
            field="마감일",
            matches_source=_normalize(card.period_end or "") == _normalize(facts.period_end or ""),
        )
    )
    shown = {_normalize(benefit) for benefit in card.benefits if benefit}
    known = {_normalize(benefit) for benefit in facts.benefits if benefit}
    checks.append(
        FieldCheck(
            field="지원혜택",
            # 표시한 것이 원장에 있는 것의 **부분집합**이면 맞은 것으로 본다. 같기를 요구하면
            # 카드가 일부만 보여 주는 정상 동작이 오류가 된다. 반대로 원장에 없는 혜택을
            # 보여 주는 것은 잡힌다 — 그것이 이 칸이 찾는 결함이다.
            matches_source=shown.issubset(known),
        )
    )
    checks.append(
        FieldCheck(
            field="공고링크",
            matches_source=_normalize(card.source_url or "") == _normalize(facts.source_url or ""),
        )
    )
    return tuple(checks)


def _card_item_id(card, item_ids: Mapping[str, str], judged: frozenset[str]) -> str:
    """이 카드가 가리킬 **정답집의 이름**.

    대표 문서의 이름을 먼저 보고, 그 질문이 판정하지 않은 이름이면 병합된 원본들 중 판정된
    것을 찾는다. 이유는 머리말에 있다 — 판정은 원본에 붙고 결과는 대표에 붙는다.

    판정된 것이 없으면 대표의 이름이다. 그때는 어느 이름을 골라도 지표가 같으므로, 사람이
    읽을 때 혼란이 적은 쪽(검색이 실제로 돌려준 대표)을 고른다.
    """
    representative = item_ids.get(card.detail_id, card.detail_id)
    if representative in judged:
        return representative
    for duplicate in card.duplicate_sources:
        name = item_ids.get(duplicate.detail_id)
        if name and name in judged:
            return name
    return representative


def _cards(
    result: SearchResult,
    labels: Mapping[str, ItemLabel],
    facts: Mapping[str, ItemFacts],
    item_ids: Mapping[str, str],
    judged: frozenset[str],
) -> tuple[CardJudgement, ...]:
    judgements: list[CardJudgement] = []
    for card in result.results:
        item_id = _card_item_id(card, item_ids, judged)
        label = labels.get(item_id, ItemLabel())
        judgements.append(
            CardJudgement(
                item_id=item_id,
                purpose_match=label.purpose_match,
                intake=_intake(card.period_start, card.period_end, as_of=result.as_of),
                eligibility=label.eligibility,
                # 서비스가 `신청 가능`으로 **확정 표시**한 것만 참이다. `unknown`은 서비스가
                # 확인이 필요하다고 말한 것이고, 그것은 요구된 동작이다.
                displayed_as_applicable=card.eligibility_status == "eligible",
                field_checks=_field_checks(card, facts.get(item_id)),
            )
        )
    return tuple(judgements)


def _claims(result: SearchResult) -> tuple[Claim, ...]:
    """주장마다 인용이 실제로 전달됐는지 본다. 모순은 판정하지 않는다(머리말)."""
    delivered = {
        citation.evidence_id: citation
        for citation in result.citations
        if _normalize(citation.original_quote)
    }
    return tuple(
        Claim(
            text=claim.text,
            grounded=bool(claim.citation_ids)
            and all(cid in delivered for cid in claim.citation_ids),
            contradicted=False,
        )
        for claim in result.claims
    )


def _found_evidence(
    question: GoldenQuestion,
    *,
    returned: Sequence[str],
    facts: Mapping[str, ItemFacts],
    top_k: int,
) -> frozenset[str]:
    """상위 K개 결과의 **본문에** 들어 있는 필수 근거.

    공고가 돌아온 것만으로 세지 않는다 — 그러면 그 공고에서 해당 조건이 사라진 뒤에도 포함으로
    세어지고, 원문이 바뀐 사실이 지표에서 보이지 않는다. 구절이 본문에 있는지까지 본다.
    """
    top = tuple(dict.fromkeys(returned))[:top_k]
    found: set[str] = set()
    for evidence in question.required_evidence:
        if evidence.item_id not in top:
            continue
        body = facts.get(evidence.item_id)
        if body is None:
            continue
        quote = _normalize(evidence.quote)
        if quote and quote in _normalize(body.text):
            found.add(evidence.evidence_id)
    return frozenset(found)


def _context_evidence(question: GoldenQuestion, result: SearchResult) -> frozenset[str]:
    """최종 답변 생성에 **실제로 전달된** 문맥에 들어 있는 필수 근거.

    전달된 문맥은 서버가 복원한 인용의 원문 구절이다. 그 구절들을 한 덩어리로 보고 필수 근거가
    그 안에 있는지 본다 — 인용 식별자를 맞추지 않는 이유: 정답집의 근거 식별자와 서버가 만든
    인용 식별자는 서로 다른 이름 공간이고, 맞추면 이름이 같을 때만 포함으로 세어진다.
    """
    delivered = _normalize(" ".join(citation.original_quote for citation in result.citations))
    if not delivered:
        return frozenset()
    return frozenset(
        evidence.evidence_id
        for evidence in question.required_evidence
        if _normalize(evidence.quote) and _normalize(evidence.quote) in delivered
    )


def _correct_facts(question: GoldenQuestion, result: SearchResult) -> frozenset[str]:
    """답변이 정확하게 답한 필수 사실.

    기대값이 적힌 사실만 센다. 적히지 않은 사실은 **맞은 것으로도 틀린 것으로도 세지 않는다** —
    대조할 것이 없는데 틀림으로 세면 정답률이 라벨의 빈칸을 따라 떨어지고, 맞음으로 세면
    기대값을 비워 두는 것이 점수를 올리는 길이 된다. 분모는 요구된 사실 전체이므로, 기대값이
    빈 사실은 **분자에 들어가지 못해 자연히 미달로 남는다**(지표가 그 수를 설명에 센다).
    """
    answer = _normalize(result.answer)
    spoken = _normalize(" ".join(claim.text for claim in result.claims))
    haystack = f"{answer} {spoken}"
    return frozenset(
        fact.fact_id
        for fact in question.required_facts
        if fact.expected and _normalize(fact.expected) in haystack
    )


def build_outcome(
    question: GoldenQuestion,
    result: SearchResult,
    *,
    labels: Mapping[str, ItemLabel] | None = None,
    facts: Mapping[str, ItemFacts] | None = None,
    item_ids: Mapping[str, str] | None = None,
    stages: Sequence[StageObservation] = (),
    stage_calls: Sequence[StageCall] = (),
    timing: ResponseTiming | None = None,
    top_k: int = 5,
) -> QuestionOutcome:
    """검색 응답 하나를 지표의 입력으로 바꾼다.

    정답집이 소유하는 열(적합·부적합·분모)은 여기서 채우지 않고 `rag_evidence`가 합칠 때
    들어온다 — 한 자리에서만 합치면 그 경계가 한 번만 적힌다. 이 함수가 채우는 것은 **회차가
    만든 사실**뿐이다.
    """
    item_labels = labels or {}
    item_facts = facts or {}
    # 원장 식별자를 정답집의 이름으로 옮긴다(머리말). 옮길 수 없는 것은 그대로 둔다 —
    # 버리면 상위 k의 자리 수가 줄어 정밀도가 올라간다.
    translate = item_ids or {}
    # **돌려준 이름과 카드의 이름이 같아야 한다.** 갈리면 재현율은 한쪽으로, 서비스 지표는
    # 다른 쪽으로 세어 같은 회차가 두 가지를 말한다.
    judged = question.relevant | question.irrelevant
    returned = tuple(_card_item_id(card, translate, judged) for card in result.results)
    claims = _claims(result)
    # 근거가 없거나 일부만 있는 질문에서 확인할 수 없는 말을 사실로 단정했는가. 답할 수 있는
    # 질문에서는 이 값을 보지 않으므로(지표가 분모를 가른다) 여기서 가르지 않는다.
    asserted = any(not claim.grounded for claim in claims)
    return QuestionOutcome(
        question_id=question.id,
        returned=returned,
        citations=tuple(
            Citation(quote=citation.original_quote, source_text=citation.original_quote)
            for citation in result.citations
        ),
        answer_text=result.answer,
        contexts=tuple(citation.original_quote for citation in result.citations),
        stages=tuple(stages),
        stage_calls=tuple(stage_calls),
        timing=timing,
        cards=_cards(result, item_labels, item_facts, translate, judged),
        claims=claims,
        retrieved_evidence=_found_evidence(
            question, returned=returned, facts=item_facts, top_k=top_k
        ),
        context_evidence=_context_evidence(question, result),
        correct_facts=_correct_facts(question, result),
        asserted_unverifiable=asserted,
        # 결과도 답변도 없으면 전체를 보류한 것이다. 되묻기(`needs_clarification`)도 보류다 —
        # 답할 수 있는 질문에 되물으면 사용자는 답을 받지 못한다.
        withheld_entirely=(not returned and not _normalize(result.answer))
        or result.status == "needs_clarification",
    )


@dataclass(frozen=True)
class RunProblem:
    """회차가 돌았지만 **그 결과를 믿을 수 없는** 사유.

    예외로 올리지 않는 이유: 질문 하나가 깨진 것이 회차 전체를 가져가면 나머지 질문의 숫자도
    사라진다. 사유를 모아 증거 파일에 함께 실어, 어느 질문이 왜 빠졌는지 남긴다.
    """

    question_id: str
    reason: str


@dataclass
class RunReport:
    """한 회차가 만든 결과와 그 과정의 사유."""

    outcomes: list[QuestionOutcome] = field(default_factory=list)
    problems: list[RunProblem] = field(default_factory=list)
