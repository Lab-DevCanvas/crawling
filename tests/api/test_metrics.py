"""
`GET /metrics/summary` 최소 테스트 — mongomock으로 라우터~레포지토리 전 계층을 검증한다.

역할/범위: 응답 필드 구성(total_activities/by_category/by_period_status/by_source/
refinement_coverage/merged_duplicates)이 실제로 채워지는지 확인한다. 집계 로직 자체의 세부
케이스는 tests/unit/test_metrics_repository.py가 이미 검증하므로 여기서는 HTTP 계약에 집중한다.
"""


def _seed(fake_db, **overrides):
    doc = {
        "opportunity_id": overrides.get("opportunity_id", "linkareer:1"),
        "title": "t",
        "source": "linkareer",
        "source_native_id": overrides.get("source_native_id", "1"),
        "category": "contest",
        "period_status": "ongoing",
        "refinement_confidence": None,
        "merged_into": None,
    }
    doc.update(overrides)
    fake_db["common_activities"].insert_one(doc)


def test_metrics_summary_empty_collection(client):
    res = client.get("/metrics/summary")
    assert res.status_code == 200
    body = res.json()
    assert body["total_activities"] == 0
    assert body["by_category"] == {}
    assert body["by_period_status"] == {}
    assert body["by_source"] == {}
    assert body["refinement_coverage"] == {"refined": 0, "not_yet_refined": 0}
    assert body["merged_duplicates"] == 0


def test_metrics_summary_aggregates_populated_collection(client, fake_db):
    _seed(
        fake_db,
        opportunity_id="linkareer:1",
        source_native_id="1",
        source="linkareer",
        category="contest",
    )
    _seed(
        fake_db,
        opportunity_id="bokjiro:1",
        source_native_id="1",
        source="bokjiro",
        category="youth-policy",
        period_status="expired",
        refinement_confidence=0.8,
    )
    _seed(
        fake_db,
        opportunity_id="linkareer:2",
        source_native_id="2",
        source="linkareer",
        category="contest",
        merged_into="linkareer:1",
    )

    res = client.get("/metrics/summary")
    assert res.status_code == 200
    body = res.json()

    assert body["total_activities"] == 3
    assert body["by_category"] == {"contest": 2, "youth-policy": 1}
    assert body["by_period_status"] == {"ongoing": 2, "expired": 1}
    assert body["by_source"] == {"linkareer": 2, "bokjiro": 1}
    assert body["refinement_coverage"] == {"refined": 1, "not_yet_refined": 2}
    assert body["merged_duplicates"] == 1
