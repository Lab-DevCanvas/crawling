"""
MetricsRepository(src/infra/repositories/metrics_repository.py) 최소 테스트 — mongomock으로 검증.

역할/범위: (1) 컬렉션이 비어 있을 때 0을 반환하는지, (2) category/period_status/source별 건수
집계가 맞는지, (3) refinement_coverage가 refinement_confidence 유무로 정확히 나뉘는지,
(4) merged_duplicates_count가 merged_into 유무로 정확히 세는지 확인한다.
"""

from datetime import date

import mongomock
import pytest

from src.infra.repositories.metrics_repository import MetricsRepository


@pytest.fixture
def db():
    return mongomock.MongoClient()["test_metrics_repository"]


def _insert(db, **overrides):
    doc = {
        "opportunity_id": overrides.get("opportunity_id", "linkareer:1"),
        "title": "t",
        "source": "linkareer",
        "source_native_id": "1",
        "category": "contest",
        "period_status": "ongoing",
        "refinement_confidence": None,
        "merged_into": None,
    }
    doc.update(overrides)
    db["common_activities"].insert_one(doc)


def test_total_activities_empty(db):
    repo = MetricsRepository(db)
    assert repo.total_activities() == 0


def test_total_activities_counts_all_documents(db):
    _insert(db, opportunity_id="a", source_native_id="1")
    _insert(db, opportunity_id="b", source_native_id="2")
    repo = MetricsRepository(db)
    assert repo.total_activities() == 2


def test_count_by_field_groups_by_value(db):
    _insert(db, opportunity_id="a", source_native_id="1", category="contest")
    _insert(db, opportunity_id="b", source_native_id="2", category="contest")
    _insert(db, opportunity_id="c", source_native_id="3", category="youth-policy")
    repo = MetricsRepository(db)
    assert repo.count_by_field("category") == {"contest": 2, "youth-policy": 1}


def test_count_by_field_excludes_null_values(db):
    _insert(db, opportunity_id="a", source_native_id="1", category="contest")
    _insert(db, opportunity_id="b", source_native_id="2", category=None)
    repo = MetricsRepository(db)
    assert repo.count_by_field("category") == {"contest": 1}


def test_refinement_coverage_splits_by_confidence_presence(db):
    _insert(db, opportunity_id="a", source_native_id="1", refinement_confidence=0.9)
    _insert(db, opportunity_id="b", source_native_id="2", refinement_confidence=None)
    _insert(db, opportunity_id="c", source_native_id="3", refinement_confidence=None)
    repo = MetricsRepository(db)
    assert repo.refinement_coverage() == {"refined": 1, "not_yet_refined": 2}


def test_merged_duplicates_count(db):
    _insert(db, opportunity_id="a", source_native_id="1", merged_into="linkareer:2")
    _insert(db, opportunity_id="b", source_native_id="2", merged_into=None)
    repo = MetricsRepository(db)
    assert repo.merged_duplicates_count() == 1


def test_period_status_is_counted_as_of_the_given_day(db):
    _insert(db, period_end="2026-12-17")
    _insert(db, period_end="2026-12-18")
    _insert(db, period_end=None)
    _insert(db, period_status="upcoming", period_end="2026-12-01")
    _insert(db, period_status="expired", period_end="2026-12-01")

    counts = MetricsRepository(db).count_by_period_status(date(2026, 12, 18))

    assert counts == {"ongoing": 2, "expired": 3}
