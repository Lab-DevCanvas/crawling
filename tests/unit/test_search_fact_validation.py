"""정제 제안은 실재 인용만 채택하고 금액 범위와 지역 역할을 보존한다."""

from src.core.services.search_fact_validation import validate_search_facts
from src.core.types.search_facts import BenefitFact, EligibilityFact, RegionFact, SearchFacts


def test_verified_facts_preserve_roles_and_do_not_use_total_as_individual():
    text = "거주지역: 서울\n활동지역: 부산\n대학생 대상\n총상금 100만원"
    facts = SearchFacts(
        regions=[
            RegionFact("서울", "residence", "거주지역: 서울"),
            RegionFact("부산", "activity", "활동지역: 부산"),
        ],
        eligibility=[EligibilityFact("대학생", "대학생 대상")],
        benefits=[BenefitFact("총상금", "100만원", "total", "총상금 100만원")],
    )
    result = validate_search_facts(facts, text)
    assert [r["codes"] for r in result["regions"]] == [["SEOUL"], ["BUSAN"]]
    assert result["benefits"][0]["amount_krw"] == 1000000
    assert result["benefits"][0]["individual_amount_krw"] is None
    assert not result["rejected"]


def test_invented_quote_region_and_amount_are_rejected():
    facts = SearchFacts(
        regions=[
            RegionFact("서울", "activity", "부산 개최"),
            RegionFact("미상", "activity", "미상"),
        ],
        eligibility=[EligibilityFact("누구나", "없는 인용")],
        benefits=[BenefitFact("상금", "500만원", "individual", "상금 100만원")],
    )
    result = validate_search_facts(facts, "부산 개최. 미상. 상금 100만원")
    assert len(result["rejected"]) == 4
    assert not result["regions"] and not result["eligibility"] and not result["benefits"]


def test_whitespace_duplicates_and_nonfinancial_benefits():
    benefit = BenefitFact("개인 상금", "100만원", "individual", "1인당 100만원")
    facts = SearchFacts(
        benefits=[benefit, benefit, BenefitFact("수료증", None, "unknown", "수료증 제공")]
    )
    result = validate_search_facts(facts, "1인당\n100만원\n수료증 제공")
    assert len(result["benefits"]) == 2
    assert result["benefits"][0]["individual_amount_krw"] == 1000000
    assert result["benefits"][1]["amount_krw"] is None


def test_semantic_review_required_and_ambiguous_award_not_personal():
    facts = SearchFacts(
        regions=[RegionFact("세종특별자치시", "coverage", "supervising_org: 세종특별자치시")],
        benefits=[BenefitFact("대상", "300만원", "individual", "대상 상금 300만원")],
        eligibility=[EligibilityFact("청년", "청년 대상")],
    )
    result = validate_search_facts(
        facts, "supervising_org: 세종특별자치시. 대상 상금 300만원. 청년 대상"
    )
    assert not result["regions"]
    assert result["benefits"][0]["individual_amount_krw"] is None
    assert result["requires_semantic_review"]
    assert not result["eligibility"][0]["usable_as_eligibility_rule"]
