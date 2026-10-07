"""검색용 정제 제안 계약. 원문 근거와 지역 역할·금액 범위를 보존한다."""

from dataclasses import dataclass, field
from typing import Literal


@dataclass
class RegionFact:
    value: str
    role: Literal["activity", "residence", "work", "coverage"]
    quote: str


@dataclass
class EligibilityFact:
    description: str
    quote: str


@dataclass
class BenefitFact:
    description: str
    amount_text: str | None
    scope: Literal["individual", "team", "total", "unknown"]
    quote: str


@dataclass
class SearchFacts:
    regions: list[RegionFact] = field(default_factory=list)
    eligibility: list[EligibilityFact] = field(default_factory=list)
    benefits: list[BenefitFact] = field(default_factory=list)
