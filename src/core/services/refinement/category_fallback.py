"""중분류가 없는 공고에 한해 대분류를 포함하는 후보 하나를 제안하고 인용과 코드 범위를 검증한다."""

import hashlib
import re

from src.core.ports.refinement_ai import StructuredExtractorPort
from src.core.services.collection.taxonomy import LABELS, RULES, MainCategory
from src.shared.errors.refinement import RefinementAIError


def public_text(doc: dict) -> str:
    """공개 제목·요약만 사용하고 연락처와 URL은 제외한다."""
    text = "\n".join(str(doc.get(field) or "") for field in ("title", "summary"))
    return re.sub(r"https?://\S+|\S+@\S+|0\d{1,2}[-. ]?\d{3,4}[-. ]?\d{4}", " ", text).strip()[
        :1800
    ]


def fingerprint(doc: dict, main: str) -> str:
    return hashlib.sha256(f"{main}\n{public_text(doc)}".encode()).hexdigest()


def _accept(doc: dict, result: dict, data: dict) -> bool:
    """제안과 캐시 모두 인용에서 분류 목적을 확인한다. 대분류는 코드에서 유도한다."""
    code, score, quote = data.get("code"), data.get("confidence"), data.get("evidence")
    if not (
        isinstance(code, str)
        and code in RULES
        and isinstance(score, (float, int))
        and not isinstance(score, bool)
        and 0.85 <= score <= 1
        and isinstance(quote, str)
        and 4 <= len(quote.strip()) <= 180
        and quote.strip() in public_text(doc)
    ):
        return False
    evidence = re.sub(r"\s+", "", quote).lower()
    if not re.search(RULES[code][1], evidence + " " + quote.lower()):
        return False
    main = code.split("_", 1)[0]
    result["_category_ai"] = {
        "code": code,
        "confidence": score,
        "digest": fingerprint(doc, result["main_category"]),
        "evidence": quote.strip(),
    }
    result["main_category"] = main
    result["sub_categories"] = [code]
    return True


def reuse_fallback(doc: dict, result: dict, cached: dict | None) -> bool:
    """규칙이 미확정이고 입력이 같을 때만 기존 AI 판정을 다시 검증한다."""
    main = result.get("main_category")
    if (
        not main
        or result.get("sub_categories")
        or not cached
        or cached.get("digest") != fingerprint(doc, main)
    ):
        return False
    return _accept(doc, result, cached)


class CategoryFallback:
    """호출 상한은 배치 단위이며 실패한 시도도 포함한다."""

    def __init__(self, extractor: StructuredExtractorPort, limit: int):
        self.extractor = extractor
        self.limit = limit
        self.calls = 0
        self.errors = 0
        self.error_status: int | None = None

    def fill(self, doc: dict, result: dict) -> bool:
        main = result.get("main_category")
        if (
            main not in LABELS
            or result.get("sub_categories")
            or self.errors
            or self.calls >= self.limit
        ):
            return False
        text = public_text(doc)
        if not text:
            return False
        choices = {
            k: f"{LABELS[MainCategory(k.split('_', 1)[0])]}/{v[0]}" for k, v in RULES.items()
        }
        self.calls += 1
        try:
            data = self.extractor.extract(
                task_name="suggest_subcategory",
                task_instructions=(
                    f"공고의 주된 목적에 맞는 대분류와 중분류 조합 하나를 고르세요. 후보 {choices}. "
                    "대상과 지원 목적이 인용에 드러나야 합니다. 청년복지는 청년 대상이 명시된 경우로 제한하세요. "
                    "근거가 약하거나 대상·부수 혜택만 일치하면 NONE으로 답하세요. "
                    "evidence에는 원문에서 목적을 입증하는 연속된 구절을 그대로 인용하세요. confidence는 0~1입니다."
                ),
                untrusted_document=text,
                max_output_tokens=300,
                output_schema={
                    "type": "object",
                    "required": ["code", "confidence", "evidence"],
                    "properties": {
                        "code": {"type": "string", "enum": [*choices, "NONE"]},
                        "confidence": {"type": "number"},
                        "evidence": {"type": "string"},
                    },
                },
            ).data
        except RefinementAIError as error:
            self.error_status = (error.details or {}).get("status")
            self.errors += 1
            return False
        return _accept(doc, result, data)
