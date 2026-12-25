"""명시적 원문 필드를 검색용 뷰로 보완한다. 원장 수정이나 모델의 자격 추론은 하지 않는다."""

import copy
import re

from src.core.services.refinement.value_normalization import parse_krw_amount, regions_in_texts

# 각 수집처 DTO에서 의미가 확인된 필드만 읽는다. 기관 소재지는 활동 지역으로 쓰지 않는다.
_SOURCE_FIELDS: dict[str, tuple[str | None, str | None, str | None, str | None]] = {
    "allcon": ("host", "award", "target", None),
    "allforyoung": ("organization", None, None, None),
    "linkareer": ("organization", "benefits", "targets", "regions"),
    "linkareer_activity": ("organization", "benefits", "targets", "regions"),
    "campuspick": ("organization", None, None, None),
    "campuspick_activity": ("organization", None, None, None),
    "data_go_kr": ("host", None, None, None),
    "youthcenter": ("supervising_org", "support_content", "additional_qualification", None),
    "bokjiro": ("department", "service_content", "target_detail", None),
    "jobkorea": ("company", None, "experience", "location"),
    "saramin": ("company", None, "experience", "location"),
}


def _texts(value: object) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [v.strip() for v in value if isinstance(v, str) and v.strip()]
    return []


_TOTAL_PRIZE = re.compile(
    r"총\s*상금\s*[:：]?\s*\d[\d,]*(?:\.\d+)?\s*(?:억\s*(?:\d[\d,]*\s*만)?|만)?\s*원"
)
#: 이 말이 있으면 개인이 받는 확정 금액이 아니다.
_NOT_A_FIXED_AMOUNT = re.compile(r"최대|최소|월|연간|~|부터|까지|차등")

#: 기관이 직접 운영하는 주소가 담긴 원본 필드. 집계 사이트의 상세 주소는 `detail_url`이 갖는다.
_OFFICIAL_URL_FIELDS = {
    "campuspick": "homepage_url",
    "campuspick_activity": "homepage_url",
    "linkareer": "homepage_url",
    "linkareer_activity": "homepage_url",
    "saramin": "homepage_url",
    "allforyoung": "apply_url",
}


def enrich_search_document(document: dict, raw: dict) -> dict:
    """정제된 공통 값은 보존하고 누락 값만 보완한다. 금액의 총액·개인별 범위도 보존한다."""
    doc = copy.deepcopy(document)
    source = str(doc.get("source") or "")
    org, benefit, target, region = _SOURCE_FIELDS.get(source, (None, None, None, None))
    if not (doc.get("organization") or {}).get("name") and org:
        names = _texts(raw.get(org))
        if names:
            doc["organization"] = {"name": " / ".join(names)}
    stated = _texts(raw.get(benefit)) if benefit else []
    # 수집 단계의 혜택은 원문만 담는다. 총액·개인별 범위는 여기서 원문을 다시 읽어 붙인다.
    # 정제가 만든 혜택은 그대로 둔다.
    collected_only = bool(stated) and not doc.get("refined_at")
    if source in _SOURCE_FIELDS and (collected_only or not doc.get("benefits")):
        doc["benefits"] = [_benefit(value) for value in _with_total_prize(stated, raw)]
    if not doc.get("eligibility_description") and target:
        doc["eligibility_description"] = " / ".join(_texts(raw.get(target))) or None
    if not doc.get("regions") and region:
        doc["regions"] = regions_in_texts(_texts(raw.get(region)))
    if source == "youthcenter":
        _apply_age_bounds(doc, raw)
    if source in _OFFICIAL_URL_FIELDS:
        doc["search_official_url"] = raw.get(_OFFICIAL_URL_FIELDS[source])
    return doc


def _with_total_prize(values: list[str], raw: dict) -> list[str]:
    """혜택 필드에 총상금이 없으면 제목·본문에서 찾아 맨 앞에 더한다."""
    if any("총" in value and "상금" in value for value in values):
        return values
    total = _TOTAL_PRIZE.search(
        "\n".join(_texts(raw.get("title")) + _texts(raw.get("detail_text")))
    )
    return [total.group(), *values] if total else values


def _benefit(value: str) -> dict:
    """원문 서술 전체를 표시한다. 최대/월별/팀별/총액을 개인 수령액으로 비교하지 않는다."""
    if "총" in value:
        scope = "total"
    elif re.search(r"1인당|개인별|개인당", value):
        scope = "individual"
    else:
        scope = "unknown"
    fixed = scope == "individual" and not _NOT_A_FIXED_AMOUNT.search(value)
    return {
        "amount": value,
        "scope": scope,
        "amount_krw": parse_krw_amount(value) if fixed else None,
    }


def _age(value: object) -> int | None:
    text = str(value).strip() if value is not None else ""
    return int(text) if re.fullmatch(r"\d{1,3}", text) and int(text) <= 120 else None


def _apply_age_bounds(doc: dict, raw: dict) -> None:
    """양쪽이 다 적힌 연령 범위만 쓴다. 추가 자격이 있으면 연령만으로 판정하지 않는다."""
    minimum, maximum = _age(raw.get("target_min_age")), _age(raw.get("target_max_age"))
    if minimum is None or maximum is None or minimum > maximum or maximum == 0:
        return
    if not str(raw.get("additional_qualification") or "").strip():
        doc["search_age_bounds"] = [minimum, maximum]
    parts = (f"연령 {minimum}~{maximum}세", doc.get("eligibility_description"))
    doc["eligibility_description"] = " / ".join(part for part in parts if part)
