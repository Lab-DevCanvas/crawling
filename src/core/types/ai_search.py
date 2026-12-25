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
    #: 답은 냈지만 그 과정에서 공급자가 거절한 오류. **응답에 싣지 않는다** — 대신 답한 사실이
    #: 장애를 가리지 않도록 부르는 쪽이 운영자에게 알린다.
    fault: Exception | None = None


@dataclass
class RelevantCandidate:
    detail_id: str
    citation_ids: list[str]
    reason: str
    evidence_quote: str


@dataclass
class RelevanceSelection:
    selected: list[RelevantCandidate]
    #: 이 선택이 **원문 대조로 검증될 수 있는가**.
    #:
    #: 기본이 참인 이유: 지금 쓰는 판정은 공고마다 원문 구절을 고르고 서버가 그 구절이 실제로
    #: 근거에 있는지 대조한다 — 그 대조가 환각을 막는 장치다. 참/거짓만 답하는 판정기(구절을
    #: 고를 수 없는 분류 모델)를 끼우려면 그 대조를 할 수 없고, **그 사실을 선택이 스스로
    #: 말해야** 한다. 기본값을 참으로 둬서, 선언하지 않은 구현은 엄격한 쪽으로 검사된다.
    #:
    #: 거짓으로 적는 것은 "이 조합은 환각 방어가 한 겹 적다"는 선언이다. 그 대가를 숨기지
    #: 않으려고 조합 선언의 설명에도 적는다.
    grounded: bool = True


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
