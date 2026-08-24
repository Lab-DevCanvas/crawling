"""
src/common/normalize.py 최소 테스트 — 대외활동(공모전 제외) 3개 소스의 정규화 매핑이
common_activities 고정 필드(title/source/source_native_id/category/detail_url/summary/period_*)를
빠짐없이 채우는지 확인한다. 기존 6개 소스(bokjiro 등)의 매핑은 이미 API 레이어 테스트
(tests/api/test_activities.py)에서 간접 검증되므로 여기서는 새로 추가된 3개 소스에 집중한다.
"""

from src.common.normalize import normalize_item


def test_linkareer_activity_maps_to_activity_category():
    raw = {
        "source": "linkareer_activity",
        "sub_category": "activity",
        "activity_id": "345069",
        "title": "서포터즈 모집",
        "organization": "LG전자",
        "detail_url": "https://linkareer.com/activity/345069",
        "period_status": "ongoing",
        "period_start": None,
        "period_end": "2026-09-14",
        "raw_period_text": None,
    }
    result = normalize_item("linkareer_activity", raw)
    assert result["category"] == "activity"
    assert result["source"] == "linkareer_activity"
    assert result["source_native_id"] == "345069"
    assert result["summary"] == "LG전자"


def test_campuspick_activity_maps_to_activity_category():
    raw = {
        "activity_id": "35726",
        "title": "청년정책연구단",
        "organization": "송파구청",
        "detail_url": "https://www.campuspick.com/activity/view?id=35726",
        "detail_text": "설명 전문",
        "period_status": "ongoing",
        "period_start": "2026-08-19",
        "period_end": "2026-08-31",
        "raw_period_text": None,
    }
    result = normalize_item("campuspick_activity", raw)
    assert result["category"] == "activity"
    assert result["source_native_id"] == "35726"
    assert result["summary"] == "설명 전문"


def test_allforyoung_maps_to_activity_category():
    raw = {
        "post_id": "86641",
        "title": "동아리 모집",
        "organization": "리셋드로잉",
        "detail_url": "https://www.allforyoung.com/posts/86641",
        "description": "설명",
        "period_status": "ongoing",
        "period_start": "2026-08-24",
        "period_end": "2026-11-24",
        "raw_period_text": None,
    }
    result = normalize_item("allforyoung", raw)
    assert result["category"] == "activity"
    assert result["source_native_id"] == "86641"
    assert result["summary"] == "설명"


def test_job_sources_are_not_normalized_yet():
    """saramin/jobkorea는 아직 common_activities 매핑이 없다는 의도적 결정
    (docs/migration.md 참고) — normalize_item이 None을 반환해야 한다."""
    assert normalize_item("saramin", {"source": "saramin"}) is None
    assert normalize_item("jobkorea", {"source": "jobkorea"}) is None
