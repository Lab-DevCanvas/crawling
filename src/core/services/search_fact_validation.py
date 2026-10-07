"""추출 제안의 원문 인용을 검증한다. 모델의 의미 해석이나 신청 자격을 확정하지 않는다."""

import re
from dataclasses import asdict

from src.core.services.refinement.value_normalization import normalize_regions, parse_krw_amount
from src.core.types.search_facts import SearchFacts


def validate_search_facts(facts: SearchFacts, source_text: str) -> dict:
    """공백 정규화 후 실제 부분 문자열인 근거만 채택한다. 금액은 코드로 계산한다."""
    normalized_source = " ".join(source_text.split())
    result: dict = {
        "regions": [],
        "eligibility": [],
        "benefits": [],
        "rejected": [],
        "requires_semantic_review": True,
    }
    for group in ("regions", "eligibility", "benefits"):
        seen = set()
        for fact in getattr(facts, group):
            quote = " ".join(fact.quote.split())
            if not quote or quote not in normalized_source:
                result["rejected"].append({"group": group, "reason": "quote_not_in_source"})
                continue
            value = asdict(fact)
            if group == "regions":
                if re.search(
                    r"(?:supervising_org|organization|주관기관|주최기관|문의처)\s*[:：]", quote
                ):
                    result["rejected"].append(
                        {"group": group, "reason": "organization_is_not_region"}
                    )
                    continue
                region_text = value["value"]
                # 원문에 없는 지역 이름을 모델이 덧붙이지 못한다.
                if region_text not in quote or not normalize_regions([region_text]):
                    result["rejected"].append({"group": group, "reason": "region_not_in_quote"})
                    continue
                value["codes"] = normalize_regions([region_text])
            if group == "benefits":
                amount = value["amount_text"]
                if amount and " ".join(amount.split()) not in quote:
                    result["rejected"].append({"group": group, "reason": "amount_not_in_quote"})
                    continue
                value["amount_krw"] = parse_krw_amount(amount) if amount else None
                # 총액을 개인 수혜액으로 사용하지 않도록 별도 값으로 보존한다.
                value["individual_amount_krw"] = (
                    value["amount_krw"]
                    if value["scope"] == "individual"
                    and re.search(r"1인당|인당|개인별|개인당", quote)
                    else None
                )
            if group == "eligibility":
                value["usable_as_eligibility_rule"] = False
            key = repr(value)
            if key not in seen:
                seen.add(key)
                result[group].append(value)
    return result
