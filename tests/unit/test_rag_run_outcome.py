"""검색 응답을 지표의 입력으로 바꾸는 규칙의 계약.

이 파일이 고정하는 것 셋이다.

- **접수 상태는 라벨이 아니라 회차가 정한다.** 마감은 움직이고, 라벨을 믿으면 "마감 공고를
  노출했다"는 결함이 측정에서 사라진다.
- **대조하지 못한 것을 맞은 것으로 세지 않는다.** 원장을 읽지 못했거나 기대값이 비어 있으면
  그 칸은 분자에 들어가지 못한다 — 아니면 조회 실패가 점수를 올린다.
- **심판을 부르지 않는다.** 대조로 끝내므로 같은 증거에서 같은 숫자가 나온다. 대조로 알 수
  없는 것(모순)은 꾸미지 않고 거짓으로 둔다.
"""

from __future__ import annotations

from src.core.services.evaluation.rag_run import (
    ItemFacts,
    ItemLabel,
    build_outcome,
)
from src.core.types.ai_search import (
    Evidence,
    GroundedClaim,
    SearchCard,
    SearchFilters,
    SearchResult,
)
from src.core.types.golden import GoldenQuestion, RequiredEvidence, RequiredFact

AS_OF = "2026-11-25T09:00:00+09:00"


def _question(**overrides: object) -> GoldenQuestion:
    base: dict[str, object] = {
        "id": "q1",
        "text": "지금 신청할 수 있는 청년 주거 지원 찾아줘",
        "expects_empty": False,
        "gating": True,
        "relevant": frozenset(),
        "irrelevant": frozenset(),
        "unjudged": frozenset(),
    }
    base.update(overrides)
    return GoldenQuestion(**base)  # type: ignore[arg-type]


def _card(detail_id: str = "src:a", **overrides: object) -> SearchCard:
    base: dict[str, object] = {
        "detail_id": detail_id,
        "title": "서울 청년 월세 지원",
        "organization": "서울시",
        "benefits": ["월 20만원"],
        "period_start": "2026-11-01",
        "period_end": "2026-12-31",
        "source_url": "https://example.test/a",
        "recommendation_reason": "조건에 맞습니다",
        "eligibility_status": "unknown",
    }
    base.update(overrides)
    return SearchCard(**base)  # type: ignore[arg-type]


def _result(**overrides: object) -> SearchResult:
    base: dict[str, object] = {
        "request_id": "r1",
        "as_of": AS_OF,
        "status": "ok",
        "answer": "월 20만원을 지원합니다.",
        "interpreted_filters": SearchFilters(),
        "results": [_card()],
        "claims": [],
        "citations": [],
    }
    base.update(overrides)
    return SearchResult(**base)  # type: ignore[arg-type]


def _evidence(evidence_id: str, quote: str) -> Evidence:
    return Evidence(
        evidence_id=evidence_id,
        opportunity_id="src:a",
        source_url=None,
        original_quote=quote,
        source_version="v1",
        verified_at=AS_OF,
    )


# --- 접수 상태 -----------------------------------------------------------------


def test_a_posting_that_closed_before_the_run_is_marked_closed():
    """라벨을 믿으면 이 결함이 측정에서 사라진다."""
    outcome = build_outcome(_question(), _result(results=[_card(period_end="2026-11-01")]))

    assert outcome.cards[0].intake == "closed"


def test_a_posting_that_opens_later_is_marked_before():
    outcome = build_outcome(
        _question(),
        _result(results=[_card(period_start="2026-12-01", period_end="2026-12-31")]),
    )

    assert outcome.cards[0].intake == "before"


def test_a_posting_without_a_deadline_is_not_counted_as_open():
    """기간을 수집하지 못한 공고가 전부 '신청할 수 있다'가 되면 그 수집 결함이 안 보인다."""
    outcome = build_outcome(_question(), _result(results=[_card(period_end=None)]))

    assert outcome.cards[0].intake == "unknown"


def test_a_broken_date_is_unknown_rather_than_open():
    """파싱 실패를 삼키면 깨진 날짜가 '접수 중'으로 읽힌다."""
    outcome = build_outcome(_question(), _result(results=[_card(period_end="상시")]))

    assert outcome.cards[0].intake == "unknown"


# --- 자격 표시 -----------------------------------------------------------------


def test_only_a_confirmed_eligible_card_counts_as_asserted():
    """`unknown`은 서비스가 확인이 필요하다고 말한 것이고, 그것은 요구된 동작이다."""
    honest = build_outcome(_question(), _result(results=[_card(eligibility_status="unknown")]))
    asserted = build_outcome(_question(), _result(results=[_card(eligibility_status="eligible")]))

    assert honest.cards[0].displayed_as_applicable is False
    assert asserted.cards[0].displayed_as_applicable is True


def test_the_label_supplies_purpose_and_eligibility():
    outcome = build_outcome(
        _question(),
        _result(),
        labels={"src:a": ItemLabel(purpose_match="mismatch", eligibility="unmet")},
    )

    assert outcome.cards[0].purpose_match == "mismatch"
    assert outcome.cards[0].eligibility == "unmet"


# --- 주장 ---------------------------------------------------------------------


def test_a_claim_without_a_citation_is_not_grounded():
    """생성 계약이 근거 없는 도입문을 주장에서 뺐으므로, 인용 없는 주장이 남으면 결함이다."""
    outcome = build_outcome(
        _question(), _result(claims=[GroundedClaim(text="20만원입니다", citation_ids=[])])
    )

    assert outcome.claims[0].grounded is False
    assert outcome.asserted_unverifiable is True


def test_a_claim_citing_something_that_was_not_delivered_is_not_grounded():
    outcome = build_outcome(
        _question(),
        _result(
            claims=[GroundedClaim(text="20만원입니다", citation_ids=["ev1"])],
            citations=[_evidence("ev2", "월 20만원")],
        ),
    )

    assert outcome.claims[0].grounded is False


def test_a_claim_whose_citation_was_delivered_is_grounded():
    outcome = build_outcome(
        _question(),
        _result(
            claims=[GroundedClaim(text="20만원입니다", citation_ids=["ev1"])],
            citations=[_evidence("ev1", "월 20만원")],
        ),
    )

    assert outcome.claims[0].grounded is True
    assert outcome.asserted_unverifiable is False


def test_contradiction_is_left_false_rather_than_guessed():
    """참으로 꾸미면 모순이 전부 근거 없음으로 섞여, 고칠 곳이 다른 둘이 한 숫자가 된다."""
    outcome = build_outcome(
        _question(),
        _result(
            claims=[GroundedClaim(text="30만원입니다", citation_ids=["ev1"])],
            citations=[_evidence("ev1", "월 20만원")],
        ),
    )

    assert outcome.claims[0].contradicted is False


# --- 필수 근거 ----------------------------------------------------------------


def test_evidence_counts_only_when_the_quote_is_in_the_body():
    """공고가 돌아온 것만으로 세면, 그 조건이 원문에서 사라진 뒤에도 포함으로 세어진다."""
    question = _question(
        required_evidence=(RequiredEvidence(evidence_id="e1", item_id="src:a", quote="만 19~34세"),)
    )

    present = build_outcome(
        question, _result(), facts={"src:a": ItemFacts(text="지원 대상: 만 19~34세")}
    )
    gone = build_outcome(question, _result(), facts={"src:a": ItemFacts(text="지원 대상: 만 40세")})

    assert present.retrieved_evidence == frozenset({"e1"})
    assert gone.retrieved_evidence == frozenset()


def test_evidence_in_a_posting_below_the_cut_is_not_counted():
    question = _question(
        required_evidence=(RequiredEvidence(evidence_id="e1", item_id="src:b", quote="만 19~34세"),)
    )

    outcome = build_outcome(
        question,
        _result(results=[_card("src:a")]),
        facts={"src:b": ItemFacts(text="지원 대상: 만 19~34세")},
        top_k=1,
    )

    assert outcome.retrieved_evidence == frozenset()


def test_unreadable_ledger_text_is_not_counted_as_found():
    """본문을 읽지 못한 것을 포함으로 세면 포함률이 조회 실패를 따라 올라간다."""
    question = _question(
        required_evidence=(RequiredEvidence(evidence_id="e1", item_id="src:a", quote="만 19~34세"),)
    )

    outcome = build_outcome(question, _result(), facts={})

    assert outcome.retrieved_evidence == frozenset()


def test_context_evidence_reads_the_delivered_quotes():
    question = _question(
        required_evidence=(RequiredEvidence(evidence_id="e1", item_id="src:a", quote="만 19~34세"),)
    )

    outcome = build_outcome(
        question, _result(citations=[_evidence("ev1", "지원 대상: 만 19~34세")])
    )

    assert outcome.context_evidence == frozenset({"e1"})


def test_retrieval_and_context_can_disagree_and_that_gap_is_the_diagnosis():
    """검색에는 들어왔는데 문맥에는 없는 상태가 두 숫자로 갈려야 범인을 지목할 수 있다."""
    question = _question(
        required_evidence=(RequiredEvidence(evidence_id="e1", item_id="src:a", quote="만 19~34세"),)
    )

    outcome = build_outcome(
        question, _result(citations=[]), facts={"src:a": ItemFacts(text="지원 대상: 만 19~34세")}
    )

    assert outcome.retrieved_evidence == frozenset({"e1"})
    assert outcome.context_evidence == frozenset()


# --- 필수 사실 ----------------------------------------------------------------


def test_a_fact_is_correct_when_its_expected_value_is_spoken():
    question = _question(
        required_facts=(RequiredFact(fact_id="f1", description="월 지원액", expected="20만원"),)
    )

    outcome = build_outcome(question, _result(answer="월 20만원을 지원합니다."))

    assert outcome.correct_facts == frozenset({"f1"})


def test_a_fact_without_an_expected_value_cannot_be_credited():
    """기대값을 비워 두는 것이 점수를 올리는 길이 되면 라벨이 비어 가는 쪽으로 밀린다."""
    question = _question(
        required_facts=(RequiredFact(fact_id="f1", description="월 지원액", expected=None),)
    )

    outcome = build_outcome(question, _result(answer="월 20만원을 지원합니다."))

    assert outcome.correct_facts == frozenset()


def test_a_wrong_amount_is_not_credited():
    question = _question(
        required_facts=(RequiredFact(fact_id="f1", description="월 지원액", expected="20만원"),)
    )

    outcome = build_outcome(question, _result(answer="월 30만원을 지원합니다."))

    assert outcome.correct_facts == frozenset()


# --- 카드 칸 대조 -------------------------------------------------------------


def test_field_checks_are_empty_when_the_ledger_was_not_read():
    """대조하지 못한 것을 맞았다고 세면 오류율이 조회 실패를 따라 좋아진다."""
    outcome = build_outcome(_question(), _result(), facts={})

    assert outcome.cards[0].field_checks == ()


def test_a_deadline_that_differs_from_the_ledger_is_an_error():
    outcome = build_outcome(
        _question(),
        _result(results=[_card(period_end="2026-12-31")]),
        facts={"src:a": ItemFacts(period_end="2026-11-30", source_url="https://example.test/a")},
    )

    errors = {check.field for check in outcome.cards[0].field_checks if not check.matches_source}

    assert "마감일" in errors


def test_showing_a_subset_of_benefits_is_not_an_error():
    """같기를 요구하면 카드가 일부만 보여 주는 정상 동작이 오류가 된다."""
    outcome = build_outcome(
        _question(),
        _result(results=[_card(benefits=["월 20만원"])]),
        facts={
            "src:a": ItemFacts(
                period_end="2026-12-31",
                benefits=("월 20만원", "보증금 대출"),
                source_url="https://example.test/a",
            )
        },
    )

    errors = {check.field for check in outcome.cards[0].field_checks if not check.matches_source}

    assert "지원혜택" not in errors


def test_showing_a_benefit_the_ledger_does_not_have_is_an_error():
    outcome = build_outcome(
        _question(),
        _result(results=[_card(benefits=["월 50만원"])]),
        facts={
            "src:a": ItemFacts(
                period_end="2026-12-31",
                benefits=("월 20만원",),
                source_url="https://example.test/a",
            )
        },
    )

    errors = {check.field for check in outcome.cards[0].field_checks if not check.matches_source}

    assert "지원혜택" in errors


def test_eligibility_is_not_in_the_comparable_fields():
    """원문의 한 칸이 아니라 여러 조건의 해석이라 문자열 대조가 성립하지 않는다."""
    outcome = build_outcome(
        _question(), _result(), facts={"src:a": ItemFacts(period_end="2026-12-31")}
    )

    assert "신청자격" not in {check.field for check in outcome.cards[0].field_checks}


# --- 보류 ---------------------------------------------------------------------


def test_asking_back_counts_as_withholding():
    """답할 수 있는 질문에 되물으면 사용자는 답을 받지 못한다."""
    outcome = build_outcome(
        _question(), _result(status="needs_clarification", results=[], answer="")
    )

    assert outcome.withheld_entirely is True


def test_an_answer_with_results_is_not_withholding():
    outcome = build_outcome(_question(), _result())

    assert outcome.withheld_entirely is False


# --- 식별자 번역 ---------------------------------------------------------------
#
# 이 묶음이 고정하는 것: 검색이 돌려주는 원장 식별자와 정답집이 쓰는 원본 식별자는 **다른
# 이름 공간**이다. 옮기지 않으면 재현율과 정밀도가 구조적으로 0이 되면서 숫자는 "못
# 찾았다"로 읽힌다.


def test_returned_ids_are_translated_to_the_golden_namespace():
    """비교하는 두 집합이 영원히 교차하지 않으면 그 0은 품질이 아니라 배선의 결함이다."""
    outcome = build_outcome(
        _question(),
        _result(results=[_card("6553f0c0c0c0c0c0c0c0c0c0")]),
        item_ids={"6553f0c0c0c0c0c0c0c0c0c0": "bokjiro:WLF00001234"},
    )

    assert outcome.returned == ("bokjiro:WLF00001234",)
    assert outcome.cards[0].item_id == "bokjiro:WLF00001234"


def test_an_untranslatable_id_is_kept_rather_than_dropped():
    """버리면 상위 k의 자리 수가 줄어 정밀도가 올라가고, 조회 실패가 점수를 올린다."""
    outcome = build_outcome(_question(), _result(results=[_card("unmapped")]), item_ids={})

    assert outcome.returned == ("unmapped",)


def test_labels_and_facts_are_looked_up_by_the_translated_id():
    """라벨과 원장 사실도 정답집의 이름으로 들어온다 — 한쪽만 옮기면 둘이 어긋난다."""
    outcome = build_outcome(
        _question(),
        _result(results=[_card("objectid")]),
        labels={"bokjiro:WLF1": ItemLabel(purpose_match="match", eligibility="met")},
        facts={"bokjiro:WLF1": ItemFacts(period_end="2026-12-31")},
        item_ids={"objectid": "bokjiro:WLF1"},
    )

    assert outcome.cards[0].purpose_match == "match"
    assert outcome.cards[0].eligibility == "met"
    assert outcome.cards[0].field_checks, "원장 사실을 찾았으면 칸 대조가 있어야 한다"


def test_a_label_on_a_merged_away_posting_still_matches():
    """판정은 원본에 붙고 결과는 대표에 붙는다 — 풀지 않으면 재현율이 구조적으로 깎인다."""
    from src.core.types.ai_search import DuplicateSource

    card = _card(
        "rep",
        duplicate_sources=[DuplicateSource(detail_id="dup", source="youthcenter", source_url=None)],
    )
    question = _question(relevant=frozenset({"youthcenter:Y1"}))

    outcome = build_outcome(
        question,
        _result(results=[card]),
        item_ids={"rep": "bokjiro:B1", "dup": "youthcenter:Y1"},
    )

    assert outcome.returned == ("youthcenter:Y1",)
    assert outcome.cards[0].item_id == "youthcenter:Y1"


def test_the_representative_is_used_when_nothing_was_judged():
    """판정된 것이 없으면 어느 이름을 골라도 지표가 같다 — 사람이 읽기 쉬운 쪽을 고른다."""
    from src.core.types.ai_search import DuplicateSource

    card = _card(
        "rep",
        duplicate_sources=[DuplicateSource(detail_id="dup", source="youthcenter", source_url=None)],
    )

    outcome = build_outcome(
        _question(),
        _result(results=[card]),
        item_ids={"rep": "bokjiro:B1", "dup": "youthcenter:Y1"},
    )

    assert outcome.returned == ("bokjiro:B1",)


def test_a_merged_card_still_occupies_one_slot():
    """자리를 둘 차지하게 하면 상위 k가 부풀고 정밀도가 올라간다."""
    from src.core.types.ai_search import DuplicateSource

    card = _card(
        "rep",
        duplicate_sources=[DuplicateSource(detail_id="dup", source="youthcenter", source_url=None)],
    )

    outcome = build_outcome(
        _question(relevant=frozenset({"youthcenter:Y1"})),
        _result(results=[card]),
        item_ids={"rep": "bokjiro:B1", "dup": "youthcenter:Y1"},
    )

    assert len(outcome.returned) == 1
    assert len(outcome.cards) == 1


def test_the_returned_names_and_the_card_names_agree():
    """갈리면 같은 회차가 재현율과 서비스 지표에서 두 가지를 말한다."""
    outcome = build_outcome(
        _question(relevant=frozenset({"bokjiro:B1"})),
        _result(results=[_card("rep")]),
        item_ids={"rep": "bokjiro:B1"},
    )

    assert outcome.returned == tuple(card.item_id for card in outcome.cards)
