"""
Collector 원본 아이템 → 공통 Activity 딕셔너리 정규화.

역할/범위: 각 collector가 반환하는 원본 필드명(사이트마다 제각각)을 `common_activities` 컬렉션의 고정
필드(title/source/source_native_id/category/detail_url/summary/period_*)로 매핑하는 유일한 지점.
새 collector를 추가하면 이 파일에 매핑 함수 하나를 추가하고 SOURCE_NORMALIZERS에 등록하면 된다
(docs/collector-integration.md "신규 collector 추가 체크리스트" 참고).

원칙: 여기서 다루지 않는 필드(예: bokjiro의 selection_criteria, linkareer의 benefits 등 사이트별 상세
필드)는 버리지 않는다 — raw 컬렉션에 원본 그대로 보존되므로, common 컬렉션은 "조회/필터링에 쓰는
정규화된 뷰"로만 존재한다.
"""

from typing import Callable

CategoryValue = str  # "contest" | "government-policy" | "job" | "activity"


def _bokjiro(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "bokjiro",
        "source_native_id": str(item.get("service_id")),
        "category": "government-policy",
        "detail_url": item.get("detail_url"),
        "summary": item.get("target_detail") or item.get("selection_criteria"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


def _youthcenter(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "youthcenter",
        "source_native_id": str(item.get("policy_id")),
        "category": "government-policy",
        "detail_url": item.get("apply_url") or item.get("ref_url"),
        "summary": item.get("description") or item.get("support_content"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


def _linkareer(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "linkareer",
        "source_native_id": str(item.get("activity_id")),
        "category": "contest",
        "detail_url": item.get("detail_url"),
        "summary": item.get("organization"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


def _allcon(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "allcon",
        "source_native_id": str(item.get("contest_id")),
        "category": "contest",
        "detail_url": item.get("detail_url"),
        "summary": item.get("award"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


def _campuspick(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "campuspick",
        "source_native_id": str(item.get("contest_id")),
        "category": "contest",
        "detail_url": item.get("detail_url"),
        "summary": item.get("detail_text"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


def _data_go_kr(item: dict) -> dict:
    # data_go_kr 목록은 사이트가 부여하는 고유 ID를 따로 내려주지 않으므로(§docs/mongodb-schema.md
    # "source_native_id를 만들 수 없는 소스" 참고), title+detail_url 조합 해시를 대체 ID로 쓴다.
    import hashlib

    fallback_id = hashlib.sha1(f"{item.get('title')}|{item.get('detail_url')}".encode("utf-8")).hexdigest()[:16]
    return {
        "title": item.get("title"),
        "source": "data_go_kr",
        "source_native_id": fallback_id,
        "category": "contest",
        "detail_url": item.get("detail_url"),
        "summary": item.get("host"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


def _linkareer_activity(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "linkareer_activity",
        "source_native_id": str(item.get("activity_id")),
        "category": "activity",
        "detail_url": item.get("detail_url"),
        "summary": item.get("organization"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


def _campuspick_activity(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "campuspick_activity",
        "source_native_id": str(item.get("activity_id")),
        "category": "activity",
        "detail_url": item.get("detail_url"),
        "summary": item.get("detail_text") or item.get("organization"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


def _allforyoung(item: dict) -> dict:
    return {
        "title": item.get("title"),
        "source": "allforyoung",
        "source_native_id": str(item.get("post_id")),
        "category": "activity",
        "detail_url": item.get("detail_url"),
        "summary": item.get("description") or item.get("organization"),
        "period_status": item.get("period_status", "unknown"),
        "period_start": item.get("period_start"),
        "period_end": item.get("period_end"),
        "raw_period_text": item.get("raw_period_text"),
    }


SOURCE_NORMALIZERS: dict[str, Callable[[dict], dict]] = {
    "bokjiro": _bokjiro,
    "youthcenter": _youthcenter,
    "linkareer": _linkareer,
    "allcon": _allcon,
    "campuspick": _campuspick,
    "data_go_kr": _data_go_kr,
    # 대외활동(공모전 제외, 2026-08-24 추가 — docs/migration.md 참고). job(saramin/jobkorea)은
    # 아직 여기 등록하지 않는다 — common_activities로 통합할지 미결정(normalize_item이 None을
    # 반환해 raw 컬렉션에만 적재되고 자동 스킵됨).
    "linkareer_activity": _linkareer_activity,
    "campuspick_activity": _campuspick_activity,
    "allforyoung": _allforyoung,
}


def normalize_item(source: str, item: dict) -> dict | None:
    """source에 등록된 정규화 함수를 적용한다. 등록되지 않은 source면 None(스킵)."""
    normalizer = SOURCE_NORMALIZERS.get(source)
    if normalizer is None:
        return None
    return normalizer(item)
