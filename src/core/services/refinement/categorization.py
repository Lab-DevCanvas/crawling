"""
AI 카테고리 재분류 — 수집 시점 정규화가 붙인 대략적 카테고리를 원문 내용을 읽고 다시 매긴다.

카테고리 이름의 유일 진실은 이 파일의 `CATEGORY_CHOICES` 상수다(공모전/대외활동/채용/인턴/
장학금/청년정책/주거/창업지원 8종). 다른 모듈·스키마·문서는 이 상수를 가리키기만 하고 목록을
복제하지 않는다 — 카테고리가 바뀌면 이 파일과 사용처만 고치면 되게 하기 위해서다.

수집 시점에 붙는 값(`src/core/services/collection/schema_mapping.py`)은 소스 단위로만 정해지므로 세부 카테고리를
알 수 없다. 이전 체계의 값(`government-policy` 등)이 남은 문서도 그대로 재분류 대상이다. 그런
값의 실제 카테고리는 내용을 읽어야 안다(예: `government-policy`였던 문서가 실제로는
청년정책/주거/창업지원 중 무엇인지는 내용을 읽어야 안다) — 그래서 규칙 기반 매핑이 아니라
AI 분류를 쓴다. `contest`/`activity`/`job`처럼 이미 `CATEGORY_CHOICES`에 있는 이름은 수집 시점
기본값으로 그대로 둬도 되지만, 세부 카테고리(예: `activity` 안의 인턴/장학금 성격)는 이 모듈의
AI 분류가 한 번 더 정확하게 잡아준다.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.core.ports.refinement_ai import StructuredExtractorPort
from src.core.services.refinement.text_extraction import extract_raw_text
from src.shared.errors.refinement import RefinementAIError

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

#: 이전 체계가 붙였고 **재분류가 아직 닿지 않은 문서에 남아 있는** 카테고리 이름.
#:
#: `CATEGORY_CHOICES`에 없지만 원장에는 실재한다. 그래서 선언(마케팅의 `prefers`처럼)이 이 값을
#: 가리키는 것은 지금 정상이고, 재분류가 끝나는 날 그 선언에서 빼는 자리다. 목록으로 두는
#: 이유: 이 사실이 문서 산문에만 있던 동안 "선언의 분야 이름이 실재하는가"를 기계가 볼 수
#: 없었다 — 오타와 낡은 이름이 같은 모양이라 둘을 가릴 근거가 없었다.
LEGACY_CATEGORIES: tuple[str, ...] = ("government-policy",)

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


def classify_category(
    source: str, raw_doc: dict, *, extractor: StructuredExtractorPort
) -> CategoryResult:
    """raw 문서 하나를 8종 카테고리 중 하나로 분류한다. `structured_extraction.py`와 동일한
    안전 원칙을 따른다: 정제할 텍스트가 없으면 AI 호출을 생략하고, 응답이 기대와 다른 형태여도
    예외를 던지지 않고 `skipped_reason`으로 표시해 배치 전체가 죽지 않게 한다."""
    raw_text = extract_raw_text(source, raw_doc)
    if not raw_text.strip():
        return _empty_result(skipped_reason="no_text")

    try:
        result = extractor.extract(
            task_instructions=_TASK_INSTRUCTIONS,
            untrusted_document=raw_text,
            task_name=_TOOL_NAME,
            output_schema=_INPUT_SCHEMA,
        )
    except RefinementAIError:
        # structured_extraction.py와 동일한 이유 — 실제 API 호출
        # 실패 한 번으로 ~1,200건짜리 배치 전체가 죽으면 안 된다.
        return _empty_result(skipped_reason="api_error")

    data = result.data
    if not isinstance(data, dict):
        return _empty_result(skipped_reason="parse_error")

    category = data.get("category")
    if category not in CATEGORY_CHOICES:
        # 스키마의 enum 제약이 있어도 방어적으로 한 번 더 확인한다(structured_extraction.py의
        # B1 교훈 — 모델 응답을 무조건 신뢰하지 않는다).
        return _empty_result(skipped_reason="parse_error")

    try:
        confidence = float(data.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0

    return CategoryResult(category=category, confidence=confidence)
