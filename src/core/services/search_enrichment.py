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


def enrich_search_document(document: dict, raw: dict) -> dict:
    """정제된 공통 값은 보존하고 누락 값만 보완한다. 금액의 총액·개인별 범위도 보존한다."""
    doc = copy.deepcopy(document)
    source = str(doc.get("source") or "")
    org, benefit, target, region = _SOURCE_FIELDS.get(source, (None, None, None, None))
    if not (doc.get("organization") or {}).get("name") and org:
        names = _texts(raw.get(org))
        if names:
            doc["organization"] = {"name": " / ".join(names)}
    # 수집 단계의 혜택은 원문만 담는다. 총액·개인별 범위는 여기서 원문을 다시 읽어 붙인다.
    # 정제가 만든 혜택은 그대로 둔다.
    collected_only = bool(benefit and _texts(raw.get(benefit)) and not doc.get("refined_at"))
    if source in _SOURCE_FIELDS and (collected_only or not doc.get("benefits")):
        values = _texts(raw.get(benefit)) if benefit else []
        if not any("총" in value and "상금" in value for value in values):
            text = "\n".join(_texts(raw.get("title")) + _texts(raw.get("detail_text")))
            total = re.search(
                r"총\s*상금\s*[:：]?\s*\d[\d,]*(?:\.\d+)?\s*(?:억\s*(?:\d[\d,]*\s*만)?|만)?\s*원",
                text,
            )
            if total:
                values.insert(0, total.group())
        doc["benefits"] = []
        for value in values:
            scope = (
                "total"
                if "총" in value
                else "individual"
                if re.search(r"1인당|개인별|개인당", value)
                else "unknown"
            )
            # 원문 서술 전체를 표시한다. 최대/월별/팀별/총액을 개인 수령액으로 비교하지 않는다.
            amount = (
                parse_krw_amount(value)
                if scope == "individual"
                and not re.search(r"최대|최소|월|연간|~|부터|까지|차등", value)
                else None
            )
            doc["benefits"].append({"amount": value, "scope": scope, "amount_krw": amount})
    if not doc.get("eligibility_description") and target:
        doc["eligibility_description"] = " / ".join(_texts(raw.get(target))) or None
    if not doc.get("regions") and region:
        doc["regions"] = regions_in_texts(_texts(raw.get(region)))
    if source == "youthcenter":
        bounds = []
        for key in ("target_min_age", "target_max_age"):
            raw_age = raw.get(key)
            text = str(raw_age).strip() if raw_age is not None else ""
            bounds.append(
                int(text) if re.fullmatch(r"\d{1,3}", text) and int(text) <= 120 else None
            )
        minimum, maximum = bounds
        if minimum is not None and maximum is not None and 0 <= minimum <= maximum and maximum > 0:
            if not str(raw.get("additional_qualification") or "").strip():
                doc["search_age_bounds"] = bounds
            description = f"연령 {bounds[0]}~{bounds[1]}세"
            doc["eligibility_description"] = " / ".join(
                filter(None, [description, doc.get("eligibility_description")])
            )
    if source in {
        "campuspick",
        "campuspick_activity",
        "linkareer",
        "linkareer_activity",
        "saramin",
    }:
        # 사람인은 집계 사이트이므로 이 자리의 뜻이 더 중요하다 — 기업 자체 주소만 들어가고,
        # 없으면 비운다. 사람인 상세 주소는 `detail_url`에 이미 있고, 그것을 여기 또 넣으면
        # "원문"이라는 이름이 뜻을 잃는다.
        doc["search_official_url"] = raw.get("homepage_url")
    elif source == "allforyoung":
        doc["search_official_url"] = raw.get("apply_url")
    return doc
