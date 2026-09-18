"""
AI 구조화 필드 추출 — raw 문서에서 `text_extraction.py`가 뽑은 정제 텍스트를 읽어 organization/
application/eligibility(서술)/benefits/regions/tags/status를 Claude API로 구조화한다.

자격조건(`eligibility_description`)은 이 단계에서는 아직 자연어 서술로만 뽑는다 — 규칙 트리
(`eligibility_rule.rule_json`)로 구조화하는 건 `src/core/services/refinement/eligibility.py`의 몫이다(그 설명
참고). 이 모듈은 그 서술을 다음 단계에 넘길 수 있도록 `ExtractionResult.eligibility_description`에
담아 반환하지만, `CommonActivity`에는 아직 이 필드를 영구 저장하지 않는다(`eligibility.py`가 rule_json으로
변환해 저장할 때 함께 정리).

신뢰도(confidence) 계산: 모델이 스스로 보고하는 `confidence`와, "근거 없는 확정 금지"(seed
evaluation_principles) 원칙에 따른 evidence 완전성 검사 중 더 낮은 쪽을 최종값으로 쓴다 — 모델이
근거 없이 값을 채우고도 confidence를 높게 보고하는 경우까지 이 모듈 선에서 한 번 더 걸러낸다.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.core.services.refinement.ai_client import RefinementAIClient
from src.core.services.refinement.text_extraction import extract_raw_text
from src.core.services.refinement.value_normalization import normalize_regions, parse_krw_amount
from src.core.types.persistence.common_activity import (
    ApplicationInfo,
    BenefitItem,
    OrganizationInfo,
)
from src.shared.errors.refinement import RefinementAIError

_TOOL_NAME = "extract_refined_fields"

_TASK_INSTRUCTIONS = (
    "너는 공모전/정책/대외활동/채용 공고 원문에서 핵심 필드를 뽑는 정보 추출기다. "
    "원문에 명시적으로 나온 내용만 채우고, 추측하거나 지어내지 마라 — 알 수 없으면 null(또는 빈 "
    "배열)로 둔다. 값을 채울 때는 반드시 그 근거가 된 원문 문장을 evidence에 그대로 인용하라 — "
    "evidence 없이 값만 채우는 것은 금지된다."
)

_INPUT_SCHEMA: dict = {
    "type": "object",
    "required": [
        "organization",
        "application",
        "eligibility_description",
        "benefits",
        "regions",
        "tags",
        "status",
        "confidence",
    ],
    "properties": {
        "organization": {
            "type": ["object", "null"],
            "required": ["name", "evidence"],
            "properties": {
                "name": {"type": ["string", "null"], "description": "주관기관명"},
                "evidence": {
                    "type": ["string", "null"],
                    "description": "원문에서 이 값의 근거가 된 문장",
                },
            },
        },
        "application": {
            "type": ["object", "null"],
            "required": ["start_date", "deadline", "url", "evidence"],
            "properties": {
                "start_date": {
                    "type": ["string", "null"],
                    "description": "지원 시작일, ISO 8601(YYYY-MM-DD)",
                },
                "deadline": {
                    "type": ["string", "null"],
                    "description": "지원 마감일, ISO 8601(YYYY-MM-DD)",
                },
                "url": {"type": ["string", "null"], "description": "실제 지원 페이지 URL"},
                "evidence": {"type": ["string", "null"]},
            },
        },
        "eligibility_description": {
            "type": ["string", "null"],
            "description": "자격조건을 서술한 원문 인용 또는 요약(구조화 규칙 변환은 다음 단계)",
        },
        "benefits": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["type", "amount", "evidence"],
                "properties": {
                    "type": {
                        "type": ["string", "null"],
                        "description": "혜택 종류(예: '상금', '수료증')",
                    },
                    "amount": {"type": ["string", "null"], "description": "금액/규모 원문"},
                    "evidence": {"type": ["string", "null"]},
                },
            },
        },
        "regions": {
            "type": "array",
            "items": {"type": "string"},
            "description": "정규화 전 원문 지역 후보",
        },
        "tags": {
            "type": "array",
            "items": {"type": "string"},
            "description": "검색용 태그(중복 제거는 호출부가 함)",
        },
        "status": {
            "type": "string",
            "enum": ["OPEN", "CLOSED", "CANCELLED", "UNKNOWN"],
            "description": "모집 상태 자체(기존 period_status와 다른 축)",
        },
        "confidence": {
            "type": "number",
            "minimum": 0,
            "maximum": 1,
            "description": "이 추출 결과 전체에 대한 모델 자신의 신뢰도",
        },
    },
}


@dataclass
class ExtractionResult:
    organization: OrganizationInfo | None
    application: ApplicationInfo | None
    eligibility_description: str | None
    benefits: list[BenefitItem]
    regions: list[str]
    tags: list[str]
    status: str | None
    confidence: float
    skipped_reason: str | None = None  # "no_text" 등 — AI 호출 자체를 안 한 경우


def _empty_result(*, skipped_reason: str) -> ExtractionResult:
    return ExtractionResult(
        organization=None,
        application=None,
        eligibility_description=None,
        benefits=[],
        regions=[],
        tags=[],
        status=None,
        confidence=0.0,
        skipped_reason=skipped_reason,
    )


def _has_evidence(evidence: object) -> bool:
    return isinstance(evidence, str) and evidence.strip() != ""


def _evidence_completeness_cap(data: dict) -> float:
    """ "근거 없는 확정 금지" 원칙을 코드로 강제한다 — 값이 채워졌는데 evidence가 비어 있는
    필드가 하나라도 있으면 전체 confidence 상한을 낮춘다(모델이 스스로 보고한 confidence를
    무조건 믿지 않는다). 값 자체가 없으면(None) 애초에 근거가 필요 없으니 감점하지 않는다.

    organization/application/benefits만 검사하는 이유(서브에이전트 검수에서 의도적 설계인지
    질문받음 — 의도적 설계임을 명시): 이 셋은 원문의 특정 문장 하나를 "그대로 추출"한 구체값이라
    evidence 인용이 자연스럽다. 반면 `status`(OPEN/CLOSED/... 분류)와 `regions`/`tags`는 문서
    전체를 읽고 내리는 분류/요약 판단이라 "근거가 된 한 문장"을 지정하는 게 오히려 부자연스럽고
    강제하면 모델이 억지로 아무 문장이나 인용하게 만들 위험이 있다. `status`는 품질 게이트
    품질 게이트와 직결되는 값이라 향후 실측 정확도가 낮게 나오면 재검토 대상이다."""
    organization = data.get("organization")
    if (
        isinstance(organization, dict)
        and organization.get("name")
        and not _has_evidence(organization.get("evidence"))
    ):
        return 0.4

    application = data.get("application")
    if isinstance(application, dict):
        has_value = (
            application.get("start_date") or application.get("deadline") or application.get("url")
        )
        if has_value and not _has_evidence(application.get("evidence")):
            return 0.4

    for benefit in data.get("benefits") or []:
        if not isinstance(benefit, dict):
            continue
        if (benefit.get("type") or benefit.get("amount")) and not _has_evidence(
            benefit.get("evidence")
        ):
            return 0.4

    return 1.0


def _safe_organization(data: dict) -> OrganizationInfo | None:
    org = data.get("organization")
    if not isinstance(org, dict):
        return None
    return OrganizationInfo(name=org.get("name"), evidence=org.get("evidence"))


def _safe_application(data: dict) -> ApplicationInfo | None:
    app = data.get("application")
    if not isinstance(app, dict):
        return None
    return ApplicationInfo(
        start_date=app.get("start_date"),
        deadline=app.get("deadline"),
        url=app.get("url"),
        evidence=app.get("evidence"),
    )


def _safe_benefits(data: dict) -> list[BenefitItem]:
    # amount_krw는 모델에게 계산시키지 않는다 — 산술은 결정론적 코드가 하는 게 안전하고 재현
    # 가능하다(src/core/services/refinement/value_normalization.py 참고). amount 원문은 그대로 둔다.
    benefits = []
    for b in data.get("benefits") or []:
        if not isinstance(b, dict):
            continue
        amount = b.get("amount")
        benefits.append(
            BenefitItem(
                type=b.get("type"),
                amount=amount,
                evidence=b.get("evidence"),
                amount_krw=parse_krw_amount(amount) if isinstance(amount, str) and amount else None,
            )
        )
    return benefits


def _safe_confidence(data: dict) -> float:
    try:
        return float(data.get("confidence", 0.0))
    except (TypeError, ValueError):
        return 0.0


def extract_structured_fields(
    source: str, raw_doc: dict, *, client: RefinementAIClient | None = None
) -> ExtractionResult:
    """raw 문서 하나에서 구조화 정제 필드를 추출한다. 정제할 자유 서술 텍스트 자체가 없으면
    (`extract_raw_text()`가 빈 문자열을 반환하면) Claude API를 호출하지 않고 바로
    `skipped_reason="no_text"`로 표시한다 — 호출부(`quality_gate.py`)가 이를 REVIEW_REQUIRED로
    처리해야 한다.

    응답 파싱은 전부 `.get()`/`isinstance` 기반 안전한 헬퍼(`_safe_*`)를 거친다 — `tool_choice`로
    스키마를 강제해도 모델이 필수 키를 빠뜨리거나(예: `evidence` 생략) 스키마 밖 키를 덧붙이는
    경우가 실제로 있을 수 있는데, 그런 응답 하나 때문에 `TypeError`가 그대로 터져 배치 전체가
    죽으면 안 된다(`ai_client.py`의 "한 항목의 실패가 배치 전체를 죽여서는 안 된다" 원칙과 동일 —
    서브에이전트 검수에서 이 크래시 경로가 실제로 없었음이 발견돼 추가함)."""
    raw_text = extract_raw_text(source, raw_doc)
    if not raw_text.strip():
        return _empty_result(skipped_reason="no_text")

    ai_client = client or RefinementAIClient()
    try:
        result = ai_client.extract_structured(
            task_instructions=_TASK_INSTRUCTIONS,
            untrusted_document=raw_text,
            tool_name=_TOOL_NAME,
            input_schema=_INPUT_SCHEMA,
        )
    except RefinementAIError:
        # 실제 API 호출 실패(레이트리밋/네트워크/응답에 tool_use 없음) — 서브에이전트 검수에서
        # 발견: 이걸 안 잡으면 ~1,200건을 순회하는 배치 중간에 일시적 장애 한 번으로 배치 전체가
        # 죽는다. "한 항목의 실패가 배치 전체를 죽여서는 안 된다" 원칙을 여기서도 지킨다.
        return _empty_result(skipped_reason="api_error")

    data = result.data
    if not isinstance(data, dict):
        return _empty_result(skipped_reason="parse_error")

    try:
        organization = _safe_organization(data)
        application = _safe_application(data)
        benefits = _safe_benefits(data)
        regions = normalize_regions([r for r in (data.get("regions") or []) if isinstance(r, str)])
        tags = [t for t in (data.get("tags") or []) if isinstance(t, str)]
        status = data.get("status") if isinstance(data.get("status"), str) else None
        eligibility_description = data.get("eligibility_description")
        if not isinstance(eligibility_description, str):
            eligibility_description = None
    except (TypeError, ValueError, AttributeError):
        # 위 안전 헬퍼들이 대부분의 이상 응답을 걸러내지만, 예상 못 한 형태가 그래도 남아있을 수
        # 있다 — 마지막 안전망으로 여기서 잡아 REVIEW_REQUIRED 처리한다(배치 전체를 죽이지 않음).
        return _empty_result(skipped_reason="parse_error")

    final_confidence = min(_safe_confidence(data), _evidence_completeness_cap(data))

    return ExtractionResult(
        organization=organization,
        application=application,
        eligibility_description=eligibility_description,
        benefits=benefits,
        regions=regions,  # normalization.py가 표준 코드로 정규화한 값
        tags=tags,
        status=status,
        confidence=final_confidence,
    )
