"""
REQ-F-010 카테고리화 — 현재 4종(`contest`/`government-policy`/`activity`/`job`) 체계를
요구사항정의서의 8종 체계로 전환한다. PM 인터뷰 결정: 기존 데이터(약 1,228건)도 이번에 함께
일괄 재분류한다(`logs/opportunity-collector.md` 2단계 인터뷰 #2).

8종 체계는 `Opportunity_Collector_요구사항정의서_역할할당.xlsx`에 이미 정의돼 있다(공모전/
대외활동/채용/인턴/장학금/청년정책/주거/창업지원) — 다만 이게 최종 확정인지는 PM이 아직 열어둔
질문이다(`logs/opportunity-collector.md` "아직 PM 판단이 필요한" 표 #7). 그래서 지금은 이
8종을 "현재 작업 기준 체계"로 코드에 반영하되, 바뀔 수 있다는 전제를 안고 간다 — 카테고리 이름을
여기 한 곳(`CATEGORY_CHOICES`)에만 상수로 두어, 나중에 세분화/조정이 오면 이 파일과 사용처만
고치면 되게 한다.

기존 4종 → 8종 매핑이 항상 1:1로 떨어지지 않는다(예: `government-policy`였던 문서가 실제로는
청년정책/주거/창업지원 중 무엇인지는 내용을 읽어야 안다) — 그래서 규칙 기반 매핑이 아니라
AI 분류를 쓴다. `contest`/`activity`/`job`은 이미 8종 목록에 그대로 있는 이름이라 재수집 시점
기본값으로 유지해도 되지만(`src/core/services/normalize.py`), 정확한 세부 카테고리(예: `activity`
안의 인턴/장학금 성격)는 이 모듈의 AI 분류가 한 번 더 정확하게 잡아준다.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.core.services.ai_client import RefinementAIClient
from src.shared.errors.refinement import RefinementAIError
from src.core.services.text_extraction import extract_raw_text

CATEGORY_CHOICES: tuple[str, ...] = (
    "contest",  # 공모전
    "activity",  # 대외활동
    "job",  # 채용
    "internship",  # 인턴
    "scholarship",  # 장학금
    "youth-policy",  # 청년정책
    "housing",  # 주거
    "startup-support",  # 창업지원
)

_TOOL_NAME = "classify_category"

_TASK_INSTRUCTIONS = (
    "너는 공모전/정책/대외활동/채용 공고를 8개 카테고리 중 하나로 분류하는 분류기다. 카테고리는 "
    "정확히 다음 중 하나여야 한다: " + ", ".join(CATEGORY_CHOICES) + ". "
    "원문 내용을 읽고 가장 적합한 카테고리 하나만 골라라 — 애매하면 가장 근접한 것 하나를 고르고, "
    "confidence를 낮게 보고해라(추측했다고 숨기지 마라)."
)

_INPUT_SCHEMA: dict = {
    "type": "object",
    "required": ["category", "confidence"],
    "properties": {
        "category": {"type": "string", "enum": list(CATEGORY_CHOICES)},
        "confidence": {
            "type": "number",
            "minimum": 0,
            "maximum": 1,
            "description": "이 분류에 대한 모델 자신의 신뢰도",
        },
    },
}


@dataclass
class CategoryResult:
    category: str | None
    confidence: float
    skipped_reason: str | None = None  # "no_text" | "parse_error"


def _empty_result(*, skipped_reason: str) -> CategoryResult:
    return CategoryResult(category=None, confidence=0.0, skipped_reason=skipped_reason)


def classify_category(source: str, raw_doc: dict, *, client: RefinementAIClient | None = None) -> CategoryResult:
    """raw 문서 하나를 8종 카테고리 중 하나로 분류한다. `structured_extraction.py`와 동일한
    안전 원칙을 따른다: 정제할 텍스트가 없으면 AI 호출을 생략하고, 응답이 기대와 다른 형태여도
    예외를 던지지 않고 `skipped_reason`으로 표시해 배치 전체가 죽지 않게 한다."""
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
        # structured_extraction.py와 동일한 이유(서브에이전트 검수에서 발견) — 실제 API 호출
        # 실패 한 번으로 ~1,200건짜리 배치 전체가 죽으면 안 된다.
        return _empty_result(skipped_reason="api_error")

    data = result.data
    if not isinstance(data, dict):
        return _empty_result(skipped_reason="parse_error")

    category = data.get("category")
    if category not in CATEGORY_CHOICES:
        # tool_choice의 enum 제약이 있어도 방어적으로 한 번 더 확인한다(structured_extraction.py의
        # B1 교훈 — 모델 응답을 무조건 신뢰하지 않는다).
        return _empty_result(skipped_reason="parse_error")

    try:
        confidence = float(data.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0

    return CategoryResult(category=category, confidence=confidence)
