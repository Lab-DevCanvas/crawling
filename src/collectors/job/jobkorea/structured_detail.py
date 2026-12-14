"""잡코리아 대상 공고의 구조화 응답을 raw 상세 필드로 옮긴다. HTML과 저장소는 모른다."""

from datetime import datetime

_EMPLOYMENTS = {
    "PERMANENT": "정규직",
    "CONTRACT": "계약직",
    "INTERN": "인턴",
    "PART_TIME": "아르바이트",
    "FREELANCER": "프리랜서",
    "DISPATCH": "파견직",
}
_CAREERS = {"NEWBIE": "신입", "EXPERIENCED": "경력", "IRRELEVANT": "경력무관"}


def _date(value: str | None) -> str | None:
    return datetime.fromisoformat(value).date().isoformat() if value else None


def _careers(items: list, *, ranges: bool) -> str | None:
    labels = []
    for item in items:
        label = _CAREERS.get(item.get("type"))
        if not label:
            continue
        limits = item.get("range") or {}
        start, end = limits.get("from"), limits.get("to")
        if ranges and label == "경력":
            if start is not None and end is not None:
                label += (
                    f" {start}년 {'이상' if limits.get('fromInclusive') else '초과'}"
                    f" ~ {end}년 {'이하' if limits.get('toInclusive') else '미만'}"
                )
            elif start is not None:
                label += f" {start}년 {'이상' if limits.get('fromInclusive') else '초과'}"
        labels.append(label)
    return "·".join(dict.fromkeys(labels)) or None


def structured_detail(queries: dict, classification: dict) -> dict:
    """공통 조건과 포지션별 조건을 구분한다. 포지션 하나의 경력을 전체 조건으로 쓰지 않는다."""
    base = (queries.get("JOBS") or {}).get("base") or {}
    overview = base.get("overview") or {}
    recruitment = overview.get("recruitment") or {}
    position_job = queries.get("POSITION_JOB") or {}
    reception = position_job.get("reception") or {}
    period = reception.get("applicationPeriod") or {}
    locations = ((base.get("workCondition") or {}).get("workplace") or {}).get(
        "locationAttributes"
    ) or []
    description = (position_job.get("jobDescription") or {}).get("textContent")
    positions = []
    for page in (queries.get("POSITION_JOB_POSITIONS") or {}).get("pages", []):
        for position in page.get("content", []):
            requirement = position.get("requirement") or {}
            condition = position.get("workCondition") or {}
            info = position.get("jobDescriptionField") or {}
            positions.append(
                {
                    "title": position.get("positionTitle"),
                    "experience": _careers(requirement.get("careers") or [], ranges=True),
                    "location": " · ".join(
                        dict.fromkeys(
                            x.get("address") or x.get("fullAddress") or ""
                            for x in condition.get("locationAttributes") or []
                        )
                    )
                    or None,
                    "employment_type": "·".join(
                        _EMPLOYMENTS.get(x, x)
                        for x in (position.get("overview") or {}).get("employmentTypes") or []
                    )
                    or None,
                    "duty": info.get("duty"),
                    "qualification": info.get("qualification"),
                    "preference": info.get("preference"),
                }
            )
    count = (position_job.get("metadata") or {}).get("positionCount")
    return {
        "start_date": _date(period.get("from") or recruitment.get("applicationStartAt")),
        "deadline": _date(period.get("to") or recruitment.get("applicationEndAt")),
        "location": " · ".join(
            dict.fromkeys(x.get("address") or x.get("fullAddress") or "" for x in locations)
        )
        or None,
        "experience": _careers((base.get("requirement") or {}).get("careers") or [], ranges=False),
        "employment_type": "·".join(
            _EMPLOYMENTS.get(x.get("employmentType"), x.get("employmentType", ""))
            for x in overview.get("employments") or []
        )
        or None,
        "job_category": [
            classification[c]
            for c in (overview.get("category") or {}).get("jobClassificationCodes", [])
            if c in classification
        ],
        "detail_text": description or None,
        "positions": positions,
        "position_count": count,
    }
