"""
`src/api/presenters/metrics_presenter.py`(집계 dict → `/metrics` 응답 모델 변환) 단위 테스트.

presenter는 순수 함수라 FastAPI 앱이나 mongomock 없이 dict만으로 검증한다.
"""

import pytest
from pydantic import ValidationError

from src.api.presenters.metrics_presenter import to_metrics_summary_response


def _summary(**overrides) -> dict:
    base = {
        "total_activities": 1000,
        "by_category": {"contest": 400, "youth-policy": 300},
        "by_period_status": {"ongoing": 900},
        "by_source": {"linkareer": 200},
        "refinement_coverage": {"refined": 700, "not_yet_refined": 300},
        "merged_duplicates": 12,
    }
    base.update(overrides)
    return base


def test_to_metrics_summary_response_maps_all_fields():
    response = to_metrics_summary_response(_summary())
    assert response.total_activities == 1000
    assert response.by_category == {"contest": 400, "youth-policy": 300}
    assert response.by_period_status == {"ongoing": 900}
    assert response.by_source == {"linkareer": 200}
    assert response.refinement_coverage == {"refined": 700, "not_yet_refined": 300}
    assert response.merged_duplicates == 12


def test_to_metrics_summary_response_allows_empty_aggregations():
    response = to_metrics_summary_response(
        _summary(total_activities=0, by_category={}, by_period_status={}, by_source={})
    )
    assert response.total_activities == 0
    assert response.by_category == {}


def test_to_metrics_summary_response_rejects_missing_metric():
    """지표가 빠진 채 0으로 보이는 것보다 변환 단계에서 실패하는 쪽이 안전하다."""
    incomplete = _summary()
    del incomplete["merged_duplicates"]
    with pytest.raises(ValidationError):
        to_metrics_summary_response(incomplete)
