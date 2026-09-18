"""
`src/api/presenters/dashboard_presenter.py`(집계 dict → `/dashboard` 응답 모델 변환) 단위 테스트.

presenter는 순수 함수라 FastAPI 앱이나 mongomock 없이 dict만으로 검증한다.
"""

from datetime import UTC, datetime

from src.api.presenters.dashboard_presenter import (
    to_dashboard_sources_response,
    to_source_dashboard_summary,
)


def _summary(**overrides) -> dict:
    base = {
        "source": "linkareer",
        "enabled": True,
        "policy_status": "APPROVED",
        "raw_count": 120,
        "common_count": 100,
        "last_collected_at": datetime(2026, 9, 1, tzinfo=UTC),
        "last_crawl_job_status": "completed",
    }
    base.update(overrides)
    return base


def test_to_source_dashboard_summary_maps_all_fields():
    summary = to_source_dashboard_summary(_summary())
    assert summary.source == "linkareer"
    assert summary.enabled is True
    assert summary.raw_count == 120
    assert summary.common_count == 100
    assert summary.last_crawl_job_status == "completed"


def test_to_source_dashboard_summary_accepts_missing_optional_values():
    """SourceConfig 레코드도 수집 이력도 없는 소스는 세 필드가 null로 온다."""
    summary = to_source_dashboard_summary(
        _summary(policy_status=None, last_collected_at=None, last_crawl_job_status=None)
    )
    assert summary.policy_status is None
    assert summary.last_collected_at is None
    assert summary.last_crawl_job_status is None


def test_to_dashboard_sources_response_keeps_service_order():
    summaries = [_summary(source="allcon"), _summary(source="bokjiro")]
    response = to_dashboard_sources_response(summaries)
    assert [item.source for item in response.sources] == ["allcon", "bokjiro"]


def test_to_dashboard_sources_response_empty():
    assert to_dashboard_sources_response([]).sources == []
