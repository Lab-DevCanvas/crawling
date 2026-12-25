"""추출 제안의 원문 인용을 검증한다. 모델의 의미 해석이나 신청 자격을 확정하지 않는다."""

import re
from collections.abc import Callable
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
    for group, complete in _COMPLETE.items():
        for fact in getattr(facts, group):
            quote = " ".join(fact.quote.split())
            value = asdict(fact)
            in_source = bool(quote) and quote in normalized_source
            reason = complete(value, quote) if in_source else "quote_not_in_source"
            if reason:
                result["rejected"].append({"group": group, "reason": reason})
            elif value not in result[group]:
                result[group].append(value)
    return result


# 아래 셋은 확인한 값을 `value`에 채우고, 받아들일 수 없으면 그 사유를 돌려준다.


def _complete_region(value: dict, quote: str) -> str | None:
    if re.search(r"(?:supervising_org|organization|주관기관|주최기관|문의처)\s*[:：]", quote):
        return "organization_is_not_region"
    codes = normalize_regions([value["value"]])
    # 원문에 없는 지역 이름을 모델이 덧붙이지 못한다.
    if value["value"] not in quote or not codes:
        return "region_not_in_quote"
    value["codes"] = codes
    return None


def _complete_eligibility(value: dict, quote: str) -> str | None:
    value["usable_as_eligibility_rule"] = False
    return None


def _complete_benefit(value: dict, quote: str) -> str | None:
    amount = value["amount_text"]
    if amount and " ".join(amount.split()) not in quote:
        return "amount_not_in_quote"
    value["amount_krw"] = parse_krw_amount(amount) if amount else None
    # 총액을 개인 수혜액으로 사용하지 않도록 별도 값으로 보존한다.
    per_person = value["scope"] == "individual" and re.search(r"1인당|인당|개인별|개인당", quote)
    value["individual_amount_krw"] = value["amount_krw"] if per_person else None
    return None


_COMPLETE: dict[str, Callable[[dict, str], str | None]] = {
    "regions": _complete_region,
    "eligibility": _complete_eligibility,
    "benefits": _complete_benefit,
}
