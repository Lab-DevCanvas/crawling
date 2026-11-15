"""AI 검색 도메인 계약. HTTP·모델 공급자·저장 기술을 참조하지 않는다."""

from dataclasses import dataclass, field
from typing import Literal

Mode = Literal["recommend", "compare", "plan"]
EligibilityStatus = Literal["eligible", "ineligible", "unknown"]


@dataclass
class SearchProfile:
    age: int | None = None
    region: str | None = None
    education: str | None = None
    employment: str | None = None
    income: float | None = None


@dataclass
class SearchFilters:
    category: str | None = None
    region: str | None = None
    deadline_after: str | None = None
    deadline_before: str | None = None
    include_expired: bool = False
    min_benefit: int | None = None
    max_benefit: int | None = None


@dataclass
class SearchHistory:
    role: Literal["user", "assistant"]
    text: str


@dataclass
class SearchIntent:
    semantic_query: str
    keywords: list[str] = field(default_factory=list)
    mode: Mode = "recommend"
    filters: SearchFilters = field(default_factory=SearchFilters)
    date_expression: Literal["none", "this_week", "this_month"] = "none"
    date_type: Literal["deadline", "available"] = "available"
    reference_indices: list[int] = field(default_factory=list)
    use_previous_results: bool = False
    profile: SearchProfile = field(default_factory=SearchProfile)
    require_eligible: bool = False
    sort: Literal["relevance", "deadline", "benefit"] = "relevance"
    unresolved_conditions: list[str] = field(default_factory=list)
    required_conditions: list[str] = field(default_factory=list)
    preferences: list[str] = field(default_factory=list)


@dataclass
class SearchCommand:
    message: str
    history: list[SearchHistory] = field(default_factory=list)
    previous_result_ids: list[str] = field(default_factory=list)
    profile: SearchProfile | None = None
    filters: SearchFilters = field(default_factory=SearchFilters)
    limit: int = 10
    conversation_id: str | None = None
    message_id: str | None = None


@dataclass
class SearchTraceEvent:
    sequence: int
    stage: str
    status: str
    at: str
    elapsed_ms: float | None = None
    data: dict = field(default_factory=dict)


@dataclass
class Evidence:
    evidence_id: str
    opportunity_id: str
    source_url: str | None
    original_quote: str
    source_version: str
    verified_at: str
    kind: Literal["source_text", "structured_field"] = "structured_field"


@dataclass
class SearchCandidate:
    detail_id: str
    document: dict
    source_version: str
    evidence: list[Evidence] = field(default_factory=list)
    score: float = 0.0


@dataclass
class DuplicateSource:
    detail_id: str
    source: str
    source_url: str | None


@dataclass
class SearchCard:
    detail_id: str
    title: str
    organization: str | None
    benefits: list[str]
    period_start: str | None
    period_end: str | None
    source_url: str | None
    recommendation_reason: str
    eligibility_status: EligibilityStatus
    citation_ids: list[str] = field(default_factory=list)

    regions: list[str] = field(default_factory=list)
    eligibility_description: str | None = None
    duplicate_sources: list[DuplicateSource] = field(default_factory=list)


@dataclass
class GroundedClaim:
    text: str
    citation_ids: list[str]


@dataclass
class Recommendation:
    detail_id: str
    reason: str
    citation_ids: list[str]


@dataclass
class Comparison:
    detail_id: str
    advantages: str
    cautions: str
    citation_ids: list[str]


@dataclass
class PlanStep:
    detail_id: str
    action: str
    citation_ids: list[str]
    suggested_date: str | None = None
    kind: Literal["suggestion"] = "suggestion"


@dataclass
class GeneratedAnswer:
    claims: list[GroundedClaim]
    recommendations: list[Recommendation]
    comparisons: list[Comparison] = field(default_factory=list)
    plan: list[PlanStep] = field(default_factory=list)


@dataclass
class SearchResult:
    request_id: str
    as_of: str
    status: Literal["ok", "needs_clarification", "no_results", "degraded"]
    answer: str
    interpreted_filters: SearchFilters
    mode: Mode = "recommend"
    results: list[SearchCard] = field(default_factory=list)
    claims: list[GroundedClaim] = field(default_factory=list)
    citations: list[Evidence] = field(default_factory=list)
    comparisons: list[Comparison] = field(default_factory=list)
    plan: list[PlanStep] = field(default_factory=list)
    retrieval_mode: Literal["keyword", "hybrid", "hybrid_rerank"] = "keyword"
    warnings: list[str] = field(default_factory=list)
    clarifying_question: str | None = None


@dataclass
class RelevantCandidate:
    detail_id: str
    citation_ids: list[str]
    reason: str
    evidence_quote: str


@dataclass
class RelevanceSelection:
    selected: list[RelevantCandidate]


@dataclass
class ConditionEvidence:
    condition_index: int
    status: Literal["supported", "contradicted", "unknown"]
    fragment_ids: list[str] = field(default_factory=list)


@dataclass
class RelevantFragment:
    fragment_id: str
    reason: str
    conditions: list[ConditionEvidence] = field(default_factory=list)


@dataclass
class FragmentSelection:
    selected: list[RelevantFragment]
