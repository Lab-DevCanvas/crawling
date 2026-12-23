"""수집 원문의 공개 가능한 설명·조건만 공통 조회 모델로 옮긴다. AI 자격 판정은 하지 않는다."""

from src.core.services.collection.activity_fields import activity_fields

# 소스마다 본문과 공개 조건의 허용 목록을 명시한다. 임의 raw 필드나 담당자 연락처는 노출하지 않는다.
SOURCE_CONTENT_FIELDS: dict[str, tuple[str | None, tuple[tuple[str, str], ...]]] = {
    "jobkorea": (
        "detail_text",
        (
            ("company", "기업"),
            ("location", "근무지"),
            ("experience", "경력"),
            ("employment_type", "고용형태"),
            ("job_category", "직무"),
        ),
    ),
    "saramin": (
        "detail_text",
        (("company", "기업"), ("location", "근무지"), ("experience", "경력")),
    ),
    "linkareer": (
        "detail_text",
        (
            ("organization", "주최기관"),
            ("targets", "지원대상"),
            ("regions", "활동지역"),
            ("benefits", "혜택"),
        ),
    ),
    "linkareer_activity": (
        "detail_text",
        (
            ("organization", "주최기관"),
            ("targets", "지원대상"),
            ("regions", "활동지역"),
            ("benefits", "혜택"),
        ),
    ),
    "campuspick": (
        "detail_text",
        (("organization", "주최기관"), ("prize_top", "최고 상금"), ("prize_total", "총 상금")),
    ),
    "campuspick_activity": ("detail_text", (("organization", "주최기관"),)),
    "allcon": (
        "detail_text",
        (("host", "주최"), ("organizer", "주관"), ("target", "지원대상"), ("award", "시상")),
    ),
    "allforyoung": ("description", (("organization", "주최기관"),)),
    "bokjiro": (
        "summary",
        (
            ("target_detail", "지원대상"),
            ("selection_criteria", "선정기준"),
            ("service_content", "지원내용"),
            ("apply_methods", "신청방법"),
            ("support_cycle", "지원주기"),
            ("provision_method", "제공방식"),
        ),
    ),
    "youthcenter": (
        "description",
        (
            ("support_content", "지원내용"),
            ("apply_method", "신청방법"),
            ("screening_method", "심사방법"),
            ("submit_documents", "제출서류"),
            ("additional_qualification", "추가조건"),
        ),
    ),
    "data_go_kr": (None, (("host", "주최기관"),)),
    "applyhome": (
        None,
        (
            ("region", "지역"),
            ("house_kind", "주택종류"),
            ("supply_type", "공급유형"),
            ("constructor", "건설사"),
            ("winner_announce_date", "당첨자 발표일"),
        ),
    ),
    "lh_apply": (
        "detail_text",
        (("region", "지역"), ("notice_type", "공고유형"), ("status", "공고상태")),
    ),
}


def _text(value: object) -> str | None:
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, list):
        return " · ".join(v.strip() for v in value if isinstance(v, str) and v.strip()) or None
    return None


def collected_content(source: str, item: dict) -> dict | None:
    """원문의 조건을 표시용으로 보존한다. 누락은 빈값이며 자격 충족으로 해석하지 않는다."""
    body, fields = SOURCE_CONTENT_FIELDS[source]
    facts = [
        {"key": key, "label": label, "value": value}
        for key, label in fields
        if (value := _text(item.get(key)))
    ]
    if source == "jobkorea":
        positions = item.get("positions") or []
        for index, position in enumerate(positions):
            title = _text(position.get("title"))
            values = [
                _text(position.get(key))
                for key in (
                    "experience",
                    "location",
                    "employment_type",
                    "duty",
                    "qualification",
                    "preference",
                )
            ]
            value = "\n".join(v for v in values if v)
            if title and value:
                facts.append({"key": f"position_{index}", "label": title, "value": value})
        count = item.get("position_count")
        if isinstance(count, int) and count > 0:
            facts.append(
                {
                    "key": "position_count",
                    "label": "모집 포지션",
                    "value": f"전체 {count}개 · 상세 {len(positions)}개 수집",
                }
            )
    description = _text(item.get(body)) if body else None
    if (
        not description
        and not facts
        and item.get("poster_activity_mode") not in ("ONLINE", "OFFLINE", "HYBRID")
    ):
        return None
    content = {"description": description, "facts": facts}
    conditions = activity_fields(content)
    mode = item.get("poster_activity_mode")
    if mode in ("ONLINE", "OFFLINE", "HYBRID"):
        conditions.setdefault("activity_mode", mode)
        if (
            mode != "ONLINE"
            and conditions["activity_mode"] == mode
            and item.get("poster_activity_regions")
            and conditions.get("activity_regions") in (None, ["NATIONWIDE"])
        ):
            conditions["activity_regions"] = item["poster_activity_regions"]
    return {**content, **conditions}
