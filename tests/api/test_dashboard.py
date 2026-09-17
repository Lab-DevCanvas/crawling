"""
`/dashboard/sources` 운영 대시보드 API 최소 테스트 — mongomock + TestClient로 라우터~서비스~
레포지토리 전 계층을 검증한다(REQ-F-026: "소스별 상태를 한눈에 보는 운영 대시보드").
"""

from src.common.source_registry import SOURCE_REGISTRY

SAMPLE_SOURCE_CONFIG = {
    "name": "링커리어",
    "collection_type": "API",
    "base_url": "https://example.com",
    "schedule": "0 3,9 * * *",
    "rate_limit": 1.0,
}


def test_list_dashboard_sources_covers_every_registered_source(client):
    res = client.get("/dashboard/sources")
    assert res.status_code == 200

    body = res.json()
    sources = {item["source"] for item in body["sources"]}
    assert sources == set(SOURCE_REGISTRY)


def test_list_dashboard_sources_reflects_source_config_and_crawl_job(client):
    client.put("/source-configs/linkareer", json=SAMPLE_SOURCE_CONFIG)
    client.put("/source-configs/linkareer/policy-status", json={"policy_status": "APPROVED"})
    client.post("/source-configs/linkareer/activate")

    res = client.get("/dashboard/sources")
    assert res.status_code == 200

    by_source = {item["source"]: item for item in res.json()["sources"]}
    linkareer = by_source["linkareer"]
    assert linkareer["enabled"] is True
    assert linkareer["policy_status"] == "APPROVED"
    assert linkareer["raw_count"] == 0
    assert linkareer["common_count"] == 0
    assert linkareer["last_collected_at"] is None
    assert linkareer["last_crawl_job_status"] is None

    # source_config가 없는 소스는 여전히 enabled=True(기본값)여야 한다.
    untouched = by_source["bokjiro"]
    assert untouched["enabled"] is True
    assert untouched["policy_status"] is None
