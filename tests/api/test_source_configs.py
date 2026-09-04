"""
`/source-configs` 소스 운영 관리 API 최소 테스트 — mongomock + TestClient로 라우터~서비스~레포지토리
전 계층을 검증한다(REQ-F-001 완료 조건: "API 소스 1개와 웹 소스 1개를 등록·수정·비활성화할 수 있다",
"비승인 소스가 수집 큐에 들어가지 않는다").
"""

SAMPLE_API_SOURCE = {
    "name": "서울청년정책",
    "collection_type": "API",
    "base_url": "https://example.go.kr",
    "schedule": "0 3,9 * * *",
    "rate_limit": 1.0,
}

SAMPLE_WEB_SOURCE = {
    "name": "테스트공모전사이트",
    "collection_type": "STATIC_WEB",
    "base_url": "https://contest.example.com",
    "schedule": "0 3,9 * * *",
    "rate_limit": 0.5,
}


def test_register_api_source_and_web_source(client):
    """완료 조건: API 소스 1개와 웹 소스 1개를 등록할 수 있다."""
    api_res = client.put("/source-configs/youthcenter", json=SAMPLE_API_SOURCE)
    assert api_res.status_code == 200
    assert api_res.json()["policy_status"] == "PENDING"
    assert api_res.json()["enabled"] is False

    web_res = client.put("/source-configs/newcontest", json=SAMPLE_WEB_SOURCE)
    assert web_res.status_code == 200
    assert web_res.json()["collection_type"] == "STATIC_WEB"

    listed = client.get("/source-configs").json()["items"]
    assert {item["source_id"] for item in listed} == {"youthcenter", "newcontest"}


def test_upsert_rejects_invalid_collection_type(client):
    res = client.put("/source-configs/x", json={**SAMPLE_API_SOURCE, "collection_type": "FTP"})
    assert res.status_code == 422


def test_update_existing_source(client):
    """완료 조건: 등록한 소스를 수정할 수 있다."""
    client.put("/source-configs/youthcenter", json=SAMPLE_API_SOURCE)
    updated = client.put("/source-configs/youthcenter", json={**SAMPLE_API_SOURCE, "rate_limit": 2.0})
    assert updated.json()["rate_limit"] == 2.0


def test_activate_requires_approved_policy_first(client):
    client.put("/source-configs/youthcenter", json=SAMPLE_API_SOURCE)

    denied = client.post("/source-configs/youthcenter/activate")
    assert denied.status_code == 409

    client.put("/source-configs/youthcenter/policy-status", json={"policy_status": "APPROVED"})
    approved = client.post("/source-configs/youthcenter/activate")
    assert approved.status_code == 200
    assert approved.json()["enabled"] is True


def test_deactivate_existing_source(client):
    """완료 조건: 등록한 소스를 비활성화할 수 있다."""
    client.put("/source-configs/youthcenter", json=SAMPLE_API_SOURCE)
    client.put("/source-configs/youthcenter/policy-status", json={"policy_status": "APPROVED"})
    client.post("/source-configs/youthcenter/activate")

    res = client.post("/source-configs/youthcenter/deactivate")
    assert res.status_code == 200
    assert res.json()["enabled"] is False


def test_get_missing_source_returns_404(client):
    res = client.get("/source-configs/no-such-source")
    assert res.status_code == 404


def test_activate_missing_source_returns_404(client):
    res = client.post("/source-configs/no-such-source/activate")
    assert res.status_code == 404
