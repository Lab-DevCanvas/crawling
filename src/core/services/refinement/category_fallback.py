"""중분류가 없는 공고에 한해 대분류를 포함하는 후보 하나를 제안하고 인용과 코드 범위를 검증한다."""

import hashlib
import re

from src.core.ports.refinement_ai import StructuredExtractorPort
from src.core.services.collection.taxonomy import LABELS, RULES, MainCategory
from src.core.services.refinement.category_meaning import meaning_match
from src.shared.errors.refinement import RefinementAIError


def public_text(doc: dict) -> str:
    """공개 제목·요약만 사용하고 연락처와 URL은 제외한다."""
    text = "\n".join(str(doc.get(field) or "") for field in ("title", "summary"))
    return re.sub(r"https?://\S+|\S+@\S+|0\d{1,2}[-. ]?\d{3,4}[-. ]?\d{4}", " ", text).strip()[
        :1800
    ]


def fingerprint(doc: dict, main: str) -> str:
    return hashlib.sha256(f"{main}\n{public_text(doc)}".encode()).hexdigest()


def _validate(doc: dict, result: dict, data: dict) -> str:
    """거절 사유만 집계하고 입력 원문이나 거절된 응답을 기록하지 않는다."""
    code, score, quote = data.get("code"), data.get("confidence"), data.get("evidence")
    if code == "NONE":
        return "abstained"
    if not isinstance(code, str) or code not in RULES:
        return "invalid_code"
    if not isinstance(score, (float, int)) or isinstance(score, bool) or not 0.85 <= score <= 1:
        return "confidence"
    if not isinstance(quote, str) or not 4 <= len(quote.strip()) <= 180:
        return "quote_length"
    text = public_text(doc)
    quote = quote.strip()
    if quote not in text:
        # 공백·줄바꿈 차이만 허용하고 원문의 연속 구절을 복원한다.
        match = re.search(r"\s+".join(map(re.escape, quote.split())), text)
        if not match or not 4 <= len(match.group()) <= 180:
            return "quote_mismatch"
        quote = match.group()
    evidence = re.sub(r"\s+", "", quote).lower()
    if code == "ACTIVITY_EVENT" and re.search(
        "스태프|스탭|운영요원|행사요원", re.sub(r"\s+", "", doc.get("title") or "")
    ):
        return "staff_recruitment"
    method = "keyword"
    if not re.search(RULES[code][1], evidence + " " + quote.lower()):
        method = meaning_match(code, quote, doc.get("title") or "")
        if not method:
            return "keyword_mismatch"
        if code.split("_", 1)[0] != result["main_category"]:
            return "meaning_parent"
        if score < 0.9:
            return "meaning_confidence"
    main = code.split("_", 1)[0]
    result["_category_ai"] = {
        "code": code,
        "confidence": score,
        "digest": fingerprint(doc, result["main_category"]),
        "evidence": quote.strip(),
    }
    if method != "keyword":
        result["_category_ai"]["match_method"] = method
    result["main_category"] = main
    result["sub_categories"] = [code]
    return ""


def _accept(doc: dict, result: dict, data: dict) -> bool:
    return not _validate(doc, result, data)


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
    if not _accept(doc, result, cached):
        return False
    if cached.get("evidence_source") == "source_recheck":
        result["_category_ai"]["evidence_source"] = "source_recheck"
    return True


class CategoryFallback:
    """호출 상한은 배치 단위이며 실패한 시도도 포함한다."""

    def __init__(self, extractor: StructuredExtractorPort, limit: int):
        self.extractor = extractor
        self.limit = limit
        self.calls = 0
        self.errors = 0
        self.rejections: dict[str, int] = {}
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
                    "기관명, 개최 장소, 행사 스태프 모집을 행사 참여와 혼동하지 마세요. "
                    "근거가 약하거나 대상·부수 혜택만 일치하면 NONE으로 답하세요. "
                    "evidence에는 원문에서 목적을 입증하는 4~180자의 연속된 구절을 그대로 인용하세요. "
                    "confidence는 0~1입니다."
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
        reason = _validate(doc, result, data)
        if reason:
            self.rejections[reason] = self.rejections.get(reason, 0) + 1
        return not reason
